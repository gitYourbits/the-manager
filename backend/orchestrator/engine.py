from __future__ import annotations

import json
import time
from typing import Any, Dict, List
import logging

from django.conf import settings
from django.db import transaction

from orchestrator.intent import classify_intent
from orchestrator.rewrite import rewrite_query
from orchestrator.persona import build_system_prompt
from common.openai_utils import OpenAIClient
from retrieval.service_kb import target_documents, select_chunks_for_docs, materialize_context
from orchestrator.budget import allocate
from retrieval.models import RetrievalLog
from memory.models import MemoryEntry
from memory.services import get_relevant as get_relevant_memories_service
from memory.services import get_memory_pack
from docs.models import Document
from accounts.models import User
from orchestrator.agentic import self_grade, heal_answer


logger = logging.getLogger(__name__)


def get_relevant_memories(artist_id: str, query: str, limit: int = 5) -> List[Dict[str, Any]]:
    qs = MemoryEntry.objects.filter(artist_id=artist_id).order_by("-salience_score", "-created_at")[:limit]
    return [{"id": str(m.id), "text": m.content, "salience": m.salience_score} for m in qs]


def _should_clarify(query: str, intent: str, context_text: str, memories: List[Dict[str, Any]]) -> bool:
    """Only clarify for truly vague/ambiguous queries that need context.
    
    Do NOT clarify for:
    - Greetings, introductions, capability questions
    - General knowledge questions
    - Specific questions (even if no evidence; let LLM handle gracefully)
    """
    q = (query or "").strip().lower()
    
    # Greetings, meta-queries about capabilities → LLM should handle naturally
    greeting_meta = {"hello", "hi", "hey", "introduce", "what can you do", "who are you", "help", "capabilities"}
    if any(g in q for g in greeting_meta):
        return False
    
    # Very short ambiguous pronouns with no context → clarify
    pronouns = {"that", "it", "those", "these", "the one", "as before"}
    if len(q) < 15 and any(p == w for p in pronouns for w in q.split()) and not context_text and not memories:
        return True
    
    # Vague action verbs with no subject and no context → clarify
    vague_actions = {"do it", "fix it", "change it", "update it", "remove it", "show me"}
    if any(va in q for va in vague_actions) and not context_text and not memories:
        return True
    
    return False


def _ensure_personal_store_id(artist_id: str) -> str:
    """Legacy function retained for ingestion tasks compatibility.
    
    Creates/retrieves OpenAI vector store IDs for backward compatibility.
    Not used in the main retrieval path (Qdrant is primary).
    """
    client = OpenAIClient()
    # Prefer DB binding first to avoid creating empty stores
    from docs.models import VectorStoreBinding, Document
    binding = VectorStoreBinding.objects.filter(scope=Document.SCOPE_PERSONAL, owner_id=artist_id).first()
    if binding:
        vsid = binding.vector_store_id
        # Mirror onto user if missing
        User.objects.filter(id=artist_id, openai_vector_store_id="").update(openai_vector_store_id=vsid)
        return vsid
    try:
        user = User.objects.get(id=artist_id)
        if user.openai_vector_store_id:
            return user.openai_vector_store_id
    except User.DoesNotExist:
        pass
    # Create and persist in both places
    vsid = client.ensure_vector_store(name=f"artist_{artist_id}")
    VectorStoreBinding.objects.update_or_create(scope=Document.SCOPE_PERSONAL, owner_id=artist_id, defaults={"vector_store_id": vsid})
    User.objects.filter(id=artist_id).update(openai_vector_store_id=vsid)
    return vsid



def orchestrate_answer(artist_id: str, artist_name: str, raw_query: str, persona: Dict[str, Any], agentic: bool = False, conversation_id: str | None = None) -> Dict[str, Any]:
    t0 = time.time()
    intent, needs_full_document = classify_intent(raw_query)
    canonical = rewrite_query(raw_query)
    logger.info("orchestrate | artist_id=%s intent=%s needs_full_doc=%s raw=%s canonical=%s", artist_id, intent, needs_full_document, raw_query, canonical)

    client = OpenAIClient()
    store_ids = []
    memories = []
    if getattr(settings, "MEMORY_ENABLED", True):
        memories = get_relevant_memories_service(artist_id, canonical, top_m=3)
    logger.info("orchestrate | stores_resolved=%s memories=%s", store_ids, [m.get("id") for m in memories])
    # Log retrieved memory snippets to aid diagnosis (truncated)
    try:
        mem_snips = [ (m.get('text','') or '')[:300] for m in memories ]
        logger.info("orchestrate | memory_snippets=%s", mem_snips)
    except Exception:
        pass

    system_prompt = build_system_prompt(artist_name, persona)

    # Prepare memory block with full content when short, otherwise balanced tri-slice
    def _slice_memory_text(text: str, budget: int) -> str:
        if not text:
            return ""
        if budget <= 0:
            return text
        if len(text) <= budget:
            return text
        third = max(1, budget // 3)
        start = text[:third]
        mid_start = max(0, (len(text) // 2) - (third // 2))
        middle = text[mid_start:mid_start + third]
        end = text[-third:]
        return f"{start} … {middle} … {end}"

    PROMPT_MEM_BUDGET = int(getattr(settings, "MEMORY_PROMPT_CHAR_BUDGET", 1500))
    mem_block = ""
    if memories:
        mem_lines = [f"- {_slice_memory_text(m.get('text',''), PROMPT_MEM_BUDGET)}" for m in memories]
        mem_block = "\n\nRelevant personal memories (use only if truly relevant):\n" + "\n".join(mem_lines)
    user_prompt = (
        f"Query: {canonical}\n\n"
        f"Use the attached vector stores to find evidence. Cite sources at the end." + mem_block
    )

    # Additional diagnostics: log prompt preview lengths and first 800 chars
    try:
        logger.info(
            "orchestrate | prompt | system_len=%s user_len=%s user_preview=%s",
            len(system_prompt or ""), len(user_prompt or ""), (user_prompt or "")[:800]
        )
    except Exception:
        pass

    logger.info("orchestrate | reached target_documents section")
    # Qdrant-based targeting and chunk selection
    logger.info("orchestrate | calling target_documents with artist_id=%s, canonical=%s", artist_id, canonical)
    try:
        docs = target_documents(artist_id or None, canonical, top_n=3)
        logger.info("orchestrate | target_documents returned %d docs: %s", len(docs), [d.get("title", "unknown") for d in docs])
    except Exception as e:
        logger.error("orchestrate | target_documents failed: %s", str(e))
        docs = []
    doc_ids = [d.get("document_id") for d in docs]
    # For rewrite intent or when full document context is needed, prefer ordered full-chunk materialization
    if intent == "rewrite_transform_document" or needs_full_document:
        # Fetch all chunks for doc_ids in ordinal order from DB
        from docs.models import DocChunk
        all_chunks_qs = DocChunk.objects.filter(document_id__in=doc_ids).order_by("document_id", "ordinal")
        logger.info("orchestrate | fetching full chunks from DB for doc_ids=%s", doc_ids)
        all_chunks = [
            {
                "document_id": str(ch.document_id),
                "ordinal": int(ch.ordinal),
                "section": ch.section,
                "score": 1.0,
                "chunk_text": ch.chunk_text,
                "chunk_tokens": int(ch.chunk_tokens or 0),
                "summary_text": ch.summary_text,
                "summary_tokens": int(ch.summary_tokens or 0),
            }
            for ch in all_chunks_qs
        ]
        chunks = all_chunks
        logger.info("orchestrate | fetched %d chunks from DB", len(chunks))
    else:
        chunks = select_chunks_for_docs(canonical, doc_ids, top_k=16)
    # Budget management
    budgets = allocate()
    total_budget = budgets["total"]
    evidence_budget = budgets["evidence"]
    titles = {str(d.id): d.title for d in Document.objects.filter(id__in=doc_ids)} if doc_ids else {}
    logger.info("orchestrate | calling materialize_context with %d chunks, budget=%d", len(chunks), evidence_budget)
    context_text, used_chunks = materialize_context(chunks, titles, evidence_budget, needs_full_document)
    logger.info("orchestrate | materialized context_len=%d chars, used_chunks=%d", len(context_text), len(used_chunks))

    mem_text = ""
    if memories:
        # Fit memories under their sub-budget
        mem_budget = budgets["memories"]
        used_mem_tokens = 0
        mem_lines = []
        for m in memories:
            t = (m.get("text") or "").strip()
            if not t:
                continue
            from orchestrator.budget import count_tokens as _ct
            need = _ct(t)
            if used_mem_tokens + need > mem_budget:
                break
            mem_lines.append(f"- {t}")
            used_mem_tokens += need
        if mem_lines:
            mem_text = "\n\nRelevant personal memories (use only if truly relevant):\n" + "\n".join(mem_lines)

    user_prompt = (
        f"Query: {canonical}\n\n"
        f"Use the evidence below only if relevant. Cite [Doc: Title] where used.\n\n"
        f"Evidence:\n{context_text}{mem_text}" if context_text or mem_text else f"Query: {canonical}"
    )
    logger.info("orchestrate | user_prompt_len=%d, context_included=%s", len(user_prompt), bool(context_text))

    # Clarifier path for vague/under-specified queries when evidence is empty
    try:
        should_clarify = _should_clarify(canonical, intent, context_text, memories)
        logger.info("orchestrate | should_clarify=%s", should_clarify)
        if should_clarify:
            clarifier = client.generate(
                system_prompt="Ask ONE short clarifying question that would let you answer precisely.",
                user_prompt=f"User query: {raw_query}\nReturn only the question.",
            ).strip()
            final_answer = clarifier or "Could you clarify what you want me to do exactly?"
        else:
            logger.info("orchestrate | calling LLM with system_len=%d, user_len=%d", len(system_prompt), len(user_prompt))
            final_answer = client.generate(system_prompt, user_prompt)
    except Exception as gen_err:
        logger.exception("orchestrate.generate failed")
        final_answer = "I hit an internal error generating the response. Please try again in a moment."
    used_store_ids = []

    # Agentic validation (opt-in)
    agentic_score = None
    agentic_pass = None
    if settings.AGENTIC_ENABLED and agentic:
        logger.info("orchestrate | agentic_enabled | starting self_grade")
        score, reasons = self_grade(canonical, final_answer)
        agentic_score = score
        if score < float(getattr(settings, "AGENTIC_THRESHOLD", 75)):
            logger.info("orchestrate | agentic_heal | score=%s threshold=%s", score, getattr(settings, "AGENTIC_THRESHOLD", 75))
            final_answer = heal_answer(canonical, final_answer)
            agentic_pass = False
        else:
            agentic_pass = True
        logger.info("orchestrate | agentic_done | score=%s pass=%s", score, agentic_pass)

    latency_ms = int((time.time() - t0) * 1000)

    # Follow-up generation removed: no suggestion is generated or persisted.

    try:
        with transaction.atomic():
            RetrievalLog.objects.create(
                artist_id=artist_id,
                query=raw_query,
                intent=intent,
                used_chunks={"doc_ids": doc_ids, "used_chunks": used_chunks},
                used_memories={"items": memories},
                response_summary=final_answer,
                token_usage={},
                latency_ms=latency_ms,
                agentic_score=agentic_score,
                agentic_pass=agentic_pass,
            )
    except Exception:
        logger.exception("orchestrate | retrieval_log_create failed")
    # Update episodic + blocks and short-term
    try:
        from memory.services import update_episodic_for_conversation, extract_blocks_and_persist, persist_short_term_and_rollup
        update_episodic_for_conversation(artist_id, conversation_id, raw_query, [c.get("chunk_text", "") for c in used_chunks][:5], final_answer)
        persist_short_term_and_rollup(artist_id, raw_query, final_answer)
        extract_blocks_and_persist(artist_id, conversation_id, raw_query, final_answer)
    except Exception:
        pass
    logger.info("orchestrate | done | latency_ms=%s used_store_ids=%s answer_chars=%s", latency_ms, used_store_ids or store_ids, len(final_answer or ""))

    return {"text": final_answer, "answer": final_answer, "intent": intent, "latency_ms": latency_ms, "usage": {}, "agentic_score": agentic_score, "agentic_pass": agentic_pass}


def orchestrate_answer_stream(artist_id: str, artist_name: str, raw_query: str, persona: Dict[str, Any], conversation_id: str | None = None):
    """Yield a final answer in small chunks after Qdrant-based retrieval.

    This preserves the streaming endpoint while avoiding OpenAI file_search.
    """
    start_time = time.time()
    # Status: understanding
    yield "__STATUS__:Understanding your request…"
    intent, needs_full_document = classify_intent(raw_query)
    canonical = rewrite_query(raw_query)
    logger.info("orchestrate_stream | artist_id=%s intent=%s needs_full_doc=%s raw=%s canonical=%s", artist_id, intent, needs_full_document, raw_query, canonical)

    memories = []
    if getattr(settings, "MEMORY_ENABLED", True):
        # Status: fetching memories
        yield "__STATUS__:Retrieving relevant memories…"
        pack = get_memory_pack(artist_id, canonical, top_blocks=5, cross_ep_limit=1, current_conversation_id=conversation_id, include_short_term=3)
        memories = (pack.get("blocks") or []) + (pack.get("short_terms") or []) + (pack.get("episodics") or [])

    system_prompt = build_system_prompt(artist_name, persona)

    # Retrieve evidence via Qdrant
    yield "__STATUS__:Searching knowledge base…"
    logger.info("orchestrate_stream | calling target_documents with artist_id=%s, canonical=%s", artist_id, canonical)
    try:
        docs = target_documents(artist_id or None, canonical, top_n=3)
        logger.info("orchestrate_stream | target_documents returned %d docs: %s", len(docs), [d.get("title", "unknown") for d in docs])
    except Exception as e:
        logger.error("orchestrate_stream | target_documents failed: %s", str(e))
        docs = []
    doc_ids = [d.get("document_id") for d in docs]
    
    if doc_ids:
        yield "__STATUS__:Loading document content…"
    
    if intent == "rewrite_transform_document" or needs_full_document:
        from docs.models import DocChunk
        all_chunks_qs = DocChunk.objects.filter(document_id__in=doc_ids).order_by("document_id", "ordinal")
        chunks = [
            {
                "document_id": str(ch.document_id),
                "ordinal": int(ch.ordinal),
                "section": ch.section,
                "score": 1.0,
                "chunk_text": ch.chunk_text,
                "chunk_tokens": int(ch.chunk_tokens or 0),
                "summary_text": ch.summary_text,
                "summary_tokens": int(ch.summary_tokens or 0),
            }
            for ch in all_chunks_qs
        ]
    else:
        if doc_ids:
            yield "__STATUS__:Selecting relevant sections…"
        chunks = select_chunks_for_docs(canonical, doc_ids, top_k=16)
    
    if chunks:
        yield "__STATUS__:Preparing context…"
    budgets = allocate()
    total_budget = budgets["total"]
    evidence_budget = budgets["evidence"]
    titles = {str(d.id): d.title for d in Document.objects.filter(id__in=doc_ids)}
    context_text, used_chunks = materialize_context(chunks, titles, evidence_budget, needs_full_document)

    mem_text = ""
    if memories:
        mem_budget = budgets["memories"]
        used_mem_tokens = 0
        mem_lines = []
        from orchestrator.budget import count_tokens as _ct
        for m in memories:
            t = (m.get("text") or "").strip()
            if not t:
                continue
            need = _ct(t)
            if used_mem_tokens + need > mem_budget:
                break
            mem_lines.append(f"- {t}")
            used_mem_tokens += need
        if mem_lines:
            mem_text = "\n\nRelevant personal memories (use only if truly relevant):\n" + "\n".join(mem_lines)

    user_prompt = (
        f"Query: {canonical}\n\n"
        f"Use the evidence below only if relevant. Cite [Doc: Title] where used.\n\n"
        f"Evidence:\n{context_text}{mem_text}" if context_text or mem_text else f"Query: {canonical}"
    )

    # Clarifier for streaming as well
    yield "__STATUS__:Generating answer…"
    try:
        if _should_clarify(canonical, intent, context_text, memories):
            text = OpenAIClient().generate(
                system_prompt="Ask ONE short clarifying question that would let you answer precisely.",
                user_prompt=f"User query: {raw_query}\nReturn only the question.",
            ).strip()
            text = text or "Could you clarify what you want me to do exactly?"
        else:
            text = OpenAIClient().generate(system_prompt, user_prompt)
    except Exception:
        logger.exception("orchestrate_stream.generate failed")
        text = "I hit an internal error generating the response. Please try again in a moment."
    
    # Stream as small chunks
    chunk_size = 500
    for i in range(0, len(text), chunk_size):
        yield text[i:i+chunk_size]

    latency_ms = int((time.time() - start_time) * 1000)
    try:
        with transaction.atomic():
            RetrievalLog.objects.create(
                artist_id=artist_id,
                query=raw_query,
                intent=intent,
                used_chunks={"doc_ids": doc_ids, "used_chunks": used_chunks},
                used_memories={"items": memories},
                response_summary=text,
                token_usage={},
                latency_ms=latency_ms,
            )
        from memory.services import update_episodic_for_conversation, extract_blocks_and_persist, persist_short_term_and_rollup
        update_episodic_for_conversation(artist_id, conversation_id, raw_query, [c.get("chunk_text", "") for c in used_chunks][:5], text)
        persist_short_term_and_rollup(artist_id, raw_query, text)
        extract_blocks_and_persist(artist_id, conversation_id, raw_query, text)
    except Exception:
        logger.exception("orchestrate_stream | post_persist failed")
    logger.info("orchestrate_stream | done | latency_ms=%s answer_chars=%s", latency_ms, len(text or ""))

