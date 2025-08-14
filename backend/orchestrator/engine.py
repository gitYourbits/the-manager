from __future__ import annotations

import json
import time
from typing import Any, Dict, List

from django.db import transaction

from orchestrator.intent import classify_intent
from orchestrator.rewrite import rewrite_query
from orchestrator.persona import build_system_prompt
from retrieval.search_service import search as blended_search
from common.openai_utils import OpenAIClient
from retrieval.models import RetrievalLog
from memory.models import MemoryEntry


def get_relevant_memories(artist_id: str, query: str, limit: int = 5) -> List[Dict[str, Any]]:
    # Simple heuristic: most recent, high-salience memories
    qs = MemoryEntry.objects.filter(artist_id=artist_id).order_by("-salience_score", "-created_at")[:limit]
    return [{"id": str(m.id), "text": m.content, "salience": m.salience_score} for m in qs]


def orchestrate_answer(artist_id: str, artist_name: str, raw_query: str, persona: Dict[str, Any], mode: str = "blended") -> Dict[str, Any]:
    t0 = time.time()
    intent = classify_intent(raw_query)
    canonical = rewrite_query(raw_query)

    # Retrieve
    evidence = blended_search(canonical, artist_id=artist_id, mode=mode, N=8, K=50)
    memories = get_relevant_memories(artist_id, canonical)

    # Build prompts
    system_prompt = build_system_prompt(artist_name, persona)
    sources_lines = []
    for ev in evidence:
        did = ev.get("doc_id")
        off = ev.get("offsets", {})
        sources_lines.append(f"- {did} @ [{off.get('start')},{off.get('end')}] ({ev.get('scope')})")
    sources_section = "\n".join(sources_lines)

    user_prompt = (
        f"Query: {canonical}\n\n"
        f"Evidence snippets (cited below):\n" + "\n\n".join([f"[{e.get('doc_id')}] {e.get('text')}" for e in evidence]) + "\n\n"
        f"Memories:\n" + "\n".join([f"- {m['text']} (salience={m['salience']})" for m in memories]) + "\n\n"
        "Respond concisely, with a 'Sources' section citing doc_ids and offsets. "
        "If evidence is weak or missing, say 'insufficient evidence' and list next data to ingest."
    )

    client = OpenAIClient()
    text, usage = client.generate_with_usage(system_prompt, user_prompt)

    latency_ms = int((time.time() - t0) * 1000)
    with transaction.atomic():
        RetrievalLog.objects.create(
            artist_id=artist_id,
            query=raw_query,
            intent=intent,
            used_chunks={"doc_ids": [e.get("doc_id") for e in evidence]},
            used_memories={"ids": [m["id"] for m in memories]},
            response_summary=text[:500],
            token_usage=usage,
            latency_ms=latency_ms,
        )

    answer = text
    if "Sources" not in answer:
        answer = answer.rstrip() + "\n\nSources:\n" + sources_section

    # Persist episodic memory for this session
    try:
        from memory.services import persist_episodic_after_answer
        persist_episodic_after_answer(artist_id, raw_query, [e.get("text", "") for e in evidence][:5], answer)
    except Exception:
        pass

    return {"text": answer, "intent": intent, "latency_ms": latency_ms, "usage": usage}


