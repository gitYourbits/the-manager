from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Tuple
import logging
from datetime import datetime, timezone

from django.conf import settings
from django.db import transaction

from common.openai_utils import OpenAIClient
from memory.models import MemoryEntry, MemoryType


logger = logging.getLogger(__name__)

ALPHA = float(getattr(settings, "MEMORY_ALPHA", 0.5))
BETA = float(getattr(settings, "MEMORY_BETA", 0.3))
GAMMA = float(getattr(settings, "MEMORY_GAMMA", 0.2))
SHORT_TERM_LIMIT = int(getattr(settings, "MEMORY_SHORT_TERM_LIMIT", 8))
SHORT_TERM_CHAR_BUDGET = int(getattr(settings, "MEMORY_SHORT_TERM_CHAR_BUDGET", 4000))


def _cosine(a: List[float], b: List[float]) -> float:
	if not a or not b or len(a) != len(b):
		return 0.0
	try:
		import numpy as np  # type: ignore
		va = np.array(a, dtype=float)
		vb = np.array(b, dtype=float)
		denom = (np.linalg.norm(va) * np.linalg.norm(vb)) or 1.0
		return float(np.dot(va, vb) / denom)
	except Exception:
		# simple manual
		dot = sum(x*y for x, y in zip(a, b))
		na = math.sqrt(sum(x*x for x in a)) or 1.0
		nb = math.sqrt(sum(y*y for y in b)) or 1.0
		return float(dot / (na * nb))


def summarize_texts_snippet(texts: List[str]) -> str:
	client = OpenAIClient()
	joined = "\n".join(f"- {t}" for t in texts)
	prompt = (
		"Summarize the following conversation snippets into 2-4 sentences.\n\n" + joined
	)
	text = client.generate(
		system_prompt="You produce brief, faithful session summaries.",
		user_prompt=prompt,
	).strip()
	logger.info("memory.summarize_texts_snippet | inputs=%s chars_out=%s", len(texts), len(text or ""))
	return text


def summarize_session(raw_query: str, evidence_texts: List[str], answer_text: str) -> str:
	client = OpenAIClient()
	prompt = (
		"Summarize this session into 2-4 concise sentences capturing key decisions, constraints, and next steps.\n\n"
		f"User Query: {raw_query}\n\n"
		f"Evidence Used: \n- " + "\n- ".join(evidence_texts[:5]) + "\n\n"
		f"Assistant Answer: {answer_text}\n"
	)
	text = client.generate(
		system_prompt="You produce brief, faithful session summaries.",
		user_prompt=prompt,
	)
	text = text.strip()
	logger.info("memory.summarize_session | chars_in_evidence=%s chars_ans=%s chars_out=%s", sum(len(e) for e in evidence_texts[:5]), len(answer_text or ""), len(text or ""))
	return text


def compute_embedding_for_memory(mem: MemoryEntry) -> List[float]:
	client = OpenAIClient()
	text = mem.content or ""
	embed_char_budget = int(getattr(settings, "MEMORY_EMBED_CHAR_BUDGET", 8000))
	text_for_embedding = text[:embed_char_budget]
	try:
		vecs = client.embed(text_for_embedding)
		vec = vecs[0] if vecs else []
	except Exception:
		logger.exception("memory.compute_embedding failed; using empty vector")
		vec = []
	mem.embedding_vector = vec
	mem.save(update_fields=["embedding_vector"])
	logger.info("memory.compute_embedding | id=%s type=%s vec_dim=%s", mem.id, mem.type, len(vec or []))
	return vec


def _score_salience(mem: MemoryEntry) -> float:
	now = datetime.now(timezone.utc)
	# Prefer last_updated in metadata for recency, fallback to created_at
	last_updated = None
	try:
		lu = (mem.metadata or {}).get("last_updated")
		if lu:
			last_updated = datetime.fromisoformat(lu.replace("Z", "+00:00"))
	except Exception:
		last_updated = None
	base_time = last_updated or mem.created_at
	age_days = max(0.0, (now - base_time).total_seconds() / 86400.0)
	recency = 1.0 / (1.0 + age_days)  # 0..1
	meta = mem.metadata or {}
	freq = float(meta.get("frequency", 0))
	frequency = min(1.0, freq / 10.0)
	explicit = float(meta.get("explicit_importance", 0.0))  # 0..1 expected
	return ALPHA * recency + BETA * frequency + GAMMA * explicit


def update_salience(mem: MemoryEntry) -> float:
	score = _score_salience(mem)
	mem.salience_score = score
	mem.save(update_fields=["salience_score"])
	logger.info("memory.update_salience | id=%s score=%.3f", mem.id, score)
	return score


def touch_frequency(mem: MemoryEntry) -> None:
	meta = dict(mem.metadata or {})
	meta["frequency"] = int(meta.get("frequency", 0)) + 1
	mem.metadata = meta
	mem.save(update_fields=["metadata"])
	update_salience(mem)


def get_relevant(artist_id: str, query: str, top_m: int = 3) -> List[Dict[str, Any]]:
	client = OpenAIClient()
	try:
		vecs = client.embed(query or "")
		qvec = vecs[0] if vecs else []
	except Exception:
		logger.exception("memory.get_relevant embed failed; returning empty")
		qvec = []
	if not qvec:
		return []
	candidates = MemoryEntry.objects.filter(artist_id=artist_id).only("id", "content", "embedding_vector", "salience_score", "type").order_by("-salience_score", "-created_at")[:200]
	scored: List[Tuple[float, Dict[str, Any]]] = []
	for m in candidates:
		vec = m.embedding_vector or compute_embedding_for_memory(m)
		sim = _cosine(qvec, vec)
		boost = 0.1 if m.type == MemoryType.SHORT_TERM else 0.0
		try:
			if bool((m.metadata or {}).get("follow_up", False)):
				boost += 0.3
		except Exception:
			pass
		combo = 0.7 * sim + 0.3 * (m.salience_score or 0.0) + boost
		scored.append((combo, {"id": str(m.id), "text": m.content, "score": combo}))
	scored.sort(key=lambda x: x[0], reverse=True)
	result = [s[1] for s in scored[:top_m]]
	logger.info("memory.get_relevant | artist=%s top_m=%s candidates=%s returned=%s", artist_id, top_m, len(candidates), len(result))
	return result


def persist_episodic_after_answer(artist_id: str, raw_query: str, evidence_texts: List[str], answer_text: str, conversation_id: str | None = None) -> MemoryEntry:
    summary = summarize_session(raw_query, evidence_texts, answer_text)
    with transaction.atomic():
        mem = MemoryEntry.objects.create(
            artist_id=artist_id,
            type=MemoryType.EPISODIC,
            content=summary,
            metadata={"frequency": 1},
            conversation_id=conversation_id,
        )
        compute_embedding_for_memory(mem)
        update_salience(mem)
    logger.info("memory.persist_episodic | id=%s", mem.id)
    return mem


def persist_short_term_and_rollup(artist_id: str, query: str, answer_text: str) -> None:
	# Create a short-term memory for this turn
	st = MemoryEntry.objects.create(
		artist_id=artist_id,
		type=MemoryType.SHORT_TERM,
		content=f"Q: {query}\nA: {answer_text}",
		metadata={"frequency": 1},
	)
	compute_embedding_for_memory(st)
	update_salience(st)
	logger.info("memory.persist_short_term | id=%s", st.id)
	# Roll up if exceeding caps
	short_terms = list(MemoryEntry.objects.filter(artist_id=artist_id, type=MemoryType.SHORT_TERM).order_by("-created_at"))
	if len(short_terms) > SHORT_TERM_LIMIT or sum(len(s.content) for s in short_terms) > SHORT_TERM_CHAR_BUDGET:
		old = short_terms[SHORT_TERM_LIMIT:]
		if old:
			summary = summarize_texts_snippet([o.content for o in old])
			mem = MemoryEntry.objects.create(
				artist_id=artist_id,
				type=MemoryType.EPISODIC,
				content=summary,
				metadata={"frequency": 1},
			)
			compute_embedding_for_memory(mem)
			update_salience(mem)
			# delete old rolled-up shorts
			MemoryEntry.objects.filter(id__in=[o.id for o in old]).delete()


def persist_follow_up(artist_id: str, question_text: str) -> MemoryEntry:
	"""Persist a follow-up question as a high-importance short-term memory."""
	with transaction.atomic():
		mem = MemoryEntry.objects.create(
			artist_id=artist_id,
			type=MemoryType.SHORT_TERM,
			content=f"FOLLOW_UP_QUESTION: {question_text}",
			metadata={"frequency": 1, "follow_up": True, "explicit_importance": 1.0},
		)
		compute_embedding_for_memory(mem)
		update_salience(mem)
	logger.info("memory.persist_follow_up | id=%s", mem.id)
	return mem


def persist_block(artist_id: str, content: str, conversation_id: str | None = None, importance: float = 0.5) -> MemoryEntry:
    """Persist a significant decision/event as a BLOCK memory.

    The caller should pass concise, decision-focused content.
    """
    with transaction.atomic():
        mem = MemoryEntry.objects.create(
            artist_id=artist_id,
            type=MemoryType.BLOCK,
            content=content,
            metadata={"frequency": 1, "explicit_importance": float(importance)},
            conversation_id=conversation_id,
        )
        compute_embedding_for_memory(mem)
        update_salience(mem)
    logger.info("memory.persist_block | id=%s", mem.id)
    return mem


def get_memory_pack(artist_id: str, query: str, top_blocks: int = 5, cross_ep_limit: int = 1, current_conversation_id: str | None = None, include_short_term: int = 3) -> Dict[str, Any]:
	"""Return top BLOCK memories, SHORT_TERM memories, and episodic summaries relevant to the query.

	- Select top-k BLOCK by similarity × salience
	- Include recent SHORT_TERM memories (most recent N)
	- Include top episodic summary overall; optionally include a cross-chat episodic
	"""
	client = OpenAIClient()
	try:
		vecs = client.embed(query or "")
		qvec = vecs[0] if vecs else []
	except Exception:
		logger.exception("memory.get_memory_pack embed failed; returning empty pack")
		qvec = []
	if not qvec:
		return {"blocks": [], "short_terms": [], "episodics": []}
	cands = MemoryEntry.objects.filter(artist_id=artist_id).only("id","type","content","embedding_vector","salience_score","metadata","conversation_id").order_by("-created_at")[:300]
	blocks: list[tuple[float, MemoryEntry]] = []
	short_terms: list[tuple[float, MemoryEntry]] = []
	episodics: list[tuple[float, MemoryEntry]] = []
	for m in cands:
		vec = m.embedding_vector or compute_embedding_for_memory(m)
		sim = _cosine(qvec, vec)
		score = 0.7 * sim + 0.3 * (m.salience_score or 0.0)
		if m.type == MemoryType.BLOCK:
			blocks.append((score, m))
		elif m.type == MemoryType.SHORT_TERM:
			short_terms.append((score, m))
		elif m.type == MemoryType.EPISODIC:
			episodics.append((score, m))
	blocks.sort(key=lambda x: x[0], reverse=True)
	short_terms.sort(key=lambda x: x[0], reverse=True)
	episodics.sort(key=lambda x: x[0], reverse=True)
	top_blocks_list = [
		{"id": str(m.id), "text": m.content, "score": s}
		for s, m in blocks[:top_blocks]
	]
	# Include top SHORT_TERM memories (most recent, highest relevance)
	top_short_terms_list = [
		{"id": str(m.id), "text": m.content, "score": s}
		for s, m in short_terms[:include_short_term]
	]
	ep_pack: list[Dict[str, Any]] = []
	# Always try to include current conversation episodic first, if present
	if current_conversation_id:
		for s, m in episodics:
			if str(m.conversation_id or "") == str(current_conversation_id):
				ep_pack.append({"id": str(m.id), "text": m.content, "score": s, "conversation_id": str(m.conversation_id) if m.conversation_id else None})
				break
	# Then add the best other episodic(s) by relevance (excluding current)
	added = 0
	for s, m in episodics:
		if current_conversation_id and str(m.conversation_id or "") == str(current_conversation_id):
			continue
		ep_pack.append({"id": str(m.id), "text": m.content, "score": s, "conversation_id": str(m.conversation_id) if m.conversation_id else None})
		added += 1
		if added >= max(1, int(cross_ep_limit)):
			break
	return {"blocks": top_blocks_list, "short_terms": top_short_terms_list, "episodics": ep_pack}


def update_episodic_for_conversation(artist_id: str, conversation_id: str, new_query: str, evidence_texts: list[str], answer_text: str) -> MemoryEntry:
    """Maintain a rolling episodic summary per chat with recency emphasis.

    If an episodic exists for this conversation, re-summarize combining the
    previous summary with the new turn (favor recency). Otherwise create one.
    """
    prev = MemoryEntry.objects.filter(artist_id=artist_id, type=MemoryType.EPISODIC, conversation_id=conversation_id).order_by("-created_at").first()
    if prev:
        base = prev.content or ""
    else:
        base = ""
    client = OpenAIClient()
    joined_evidence = "\n- ".join((e or "")[:800] for e in (evidence_texts or [])[:5])
    prompt = (
        "You maintain a rolling episodic summary of a conversation between a user and their AI assistant."
        " Produce 4-6 sentences that blend:\n"
        "1. Key document insights (contracts, plans, etc.)\n"
        "2. User requests and actions (e.g., 'User asked to rewrite contract', 'User requested analysis')\n"
        "3. System actions and deliverables (e.g., 'Provided full rewrite', 'Summarized terms')\n"
        "4. Important facts or decisions mentioned\n"
        "Emphasize RECENT events strongly while retaining essential long-term context.\n\n"
        f"Previous summary (may be empty):\n{base}\n\n"
        f"New turn:\nUser Query: {new_query}\n\nEvidence used:\n- {joined_evidence}\n\nAssistant Answer: {answer_text[:1000]}\n\n"
        "Return only the updated summary (4-6 sentences, recent turns weighted heavily)."
    )
    new_summary = client.generate(system_prompt="Detailed, conversational, recency-weighted episodic summarizer.", user_prompt=prompt).strip()
    with transaction.atomic():
        if prev:
            prev.content = new_summary
            meta = dict(prev.metadata or {})
            meta["frequency"] = int(meta.get("frequency", 0)) + 1
            meta["last_updated"] = datetime.now(timezone.utc).isoformat()
            prev.metadata = meta
            prev.save(update_fields=["content", "metadata"])
            compute_embedding_for_memory(prev)
            update_salience(prev)
            mem = prev
        else:
            mem = MemoryEntry.objects.create(
                artist_id=artist_id,
                type=MemoryType.EPISODIC,
                content=new_summary,
                metadata={"frequency": 1, "last_updated": datetime.now(timezone.utc).isoformat()},
                conversation_id=conversation_id,
            )
            compute_embedding_for_memory(mem)
            update_salience(mem)
    logger.info("memory.update_episodic_for_conversation | conv=%s id=%s", conversation_id, mem.id)
    return mem


def extract_blocks_and_persist(artist_id: str, conversation_id: str | None, query_text: str, answer_text: str, max_blocks: int = 3) -> list[MemoryEntry]:
    """Extract significant user requests, decisions, and actions from a Q&A turn and persist BLOCK memories.

    Uses the LLM to extract key events from BOTH user query and assistant answer.
    Special handling for user corrections - these get higher importance scores.
    """
    if not answer_text and not query_text:
        return []
    
    # Detect if this is a correction/challenge by the user
    q_lower = (query_text or "").lower()
    correction_signals = [
        "that doesn't make sense", "that's wrong", "why would i", "why would me",
        "read again", "understand properly", "reconsider", "you're wrong",
        "that's not right", "no, i mean", "but i", "actually i", "i don't want",
        "i didn't ask for", "i asked for", "i said", "i meant"
    ]
    is_correction = any(sig in q_lower for sig in correction_signals)
    
    client = OpenAIClient()
    
    # Enhanced prompt for corrections
    if is_correction:
        prompt = (
            "⚠️ CORRECTION DETECTED: The user is challenging/correcting the assistant's previous answer.\n"
            "Extract up to " + str(max_blocks) + " significant events, EMPHASIZING:\n"
            "- What the user is correcting/challenging (e.g., 'User corrected: they want to PAY LESS to producer, not more')\n"
            "- The misunderstanding that occurred (e.g., 'Assistant misunderstood payment direction in Producer Agreement')\n"
            "- User's clarified intent or perspective\n"
            "- System's corrected understanding or action\n"
            "Be specific and capture the nature of the correction. One-line bullets.\n\n"
            f"User Query (CORRECTION):\n{query_text or 'N/A'}\n\n"
            f"Assistant Answer:\n{(answer_text or '')[:1500]}"
        )
    else:
        prompt = (
            "Extract up to " + str(max_blocks) + " significant events from this conversation turn. Include:\n"
            "- User requests/actions (e.g., 'User asked to rewrite contract', 'User requested royalty increase to 15%')\n"
            "- System actions (e.g., 'Provided full contract rewrite', 'Summarized key terms')\n"
            "- Decisions or key facts mentioned\n"
            "Be specific and actionable. One-line bullets. If none, return empty.\n\n"
            f"User Query:\n{query_text or 'N/A'}\n\n"
            f"Assistant Answer:\n{(answer_text or '')[:1500]}"
        )
    
    text = client.generate(
        system_prompt="Extract concise event bullets covering both user requests and system actions. Prioritize corrections and clarifications.",
        user_prompt=prompt
    )
    bullets = [b.strip("- ") for b in (text or "").splitlines() if b.strip()]
    out: list[MemoryEntry] = []
    
    # Corrections get higher importance score to ensure future retrieval
    importance = 0.9 if is_correction else 0.7
    logger.info("memory.extract_blocks | is_correction=%s importance=%s bullets=%s", is_correction, importance, len(bullets))
    
    for b in bullets[:max_blocks]:
        if not b:
            continue
        out.append(persist_block(artist_id, b, conversation_id=conversation_id, importance=importance))
    return out


