from __future__ import annotations

import json
import time
from typing import Any, Dict, List

from django.conf import settings
from django.db import transaction

from orchestrator.intent import classify_intent
from orchestrator.rewrite import rewrite_query
from orchestrator.persona import build_system_prompt
from common.openai_utils import OpenAIClient
from retrieval.models import RetrievalLog
from memory.models import MemoryEntry
from docs.models import Document
from accounts.models import User
from orchestrator.agentic import self_grade, heal_answer


def get_relevant_memories(artist_id: str, query: str, limit: int = 5) -> List[Dict[str, Any]]:
	qs = MemoryEntry.objects.filter(artist_id=artist_id).order_by("-salience_score", "-created_at")[:limit]
	return [{"id": str(m.id), "text": m.content, "salience": m.salience_score} for m in qs]


def _ensure_personal_store_id(artist_id: str) -> str:
	client = OpenAIClient()
	try:
		user = User.objects.get(id=artist_id)
		if user.openai_vector_store_id:
			return user.openai_vector_store_id
		vsid = client.ensure_vector_store(name=f"artist_{artist_id}")
		user.openai_vector_store_id = vsid
		user.save(update_fields=["openai_vector_store_id"])
		return vsid
	except User.DoesNotExist:
		return client.ensure_vector_store(name=f"artist_{artist_id}")


def _vector_store_ids_for_mode(artist_id: str, mode: str) -> List[str]:
	ids: List[str] = []
	if mode in ("global", "blended") and settings.OPENAI_VECTORSTORE_GLOBAL_ID:
		ids.append(settings.OPENAI_VECTORSTORE_GLOBAL_ID)
	if artist_id and mode in ("personal", "blended"):
		ids.append(_ensure_personal_store_id(artist_id))
	return ids


def orchestrate_answer(artist_id: str, artist_name: str, raw_query: str, persona: Dict[str, Any], mode: str = "blended", agentic: bool = False) -> Dict[str, Any]:
	t0 = time.time()
	intent = classify_intent(raw_query)
	canonical = rewrite_query(raw_query)

	client = OpenAIClient()
	store_ids = _vector_store_ids_for_mode(artist_id, mode)
	memories = get_relevant_memories(artist_id, canonical)

	system_prompt = build_system_prompt(artist_name, persona)
	user_prompt = (
		f"Query: {canonical}\n\n"
		f"Use the attached vector stores to find evidence. Cite sources at the end."
	)

	answer = client.respond_with_file_search(system_prompt, user_prompt, store_ids)

	# Agentic validation (opt-in)
	agentic_score = None
	agentic_pass = None
	if settings.AGENTIC_ENABLED and agentic:
		score, reasons = self_grade(canonical, answer)
		agentic_score = score
		if score < float(getattr(settings, "AGENTIC_THRESHOLD", 75)):
			answer = heal_answer(canonical, answer)
			agentic_pass = False
		else:
			agentic_pass = True

	latency_ms = int((time.time() - t0) * 1000)

	with transaction.atomic():
		RetrievalLog.objects.create(
			artist_id=artist_id,
			query=raw_query,
			intent=intent,
			used_chunks={"vector_store_ids": store_ids},
			used_memories={"ids": [m["id"] for m in memories]},
			response_summary=answer[:500],
			token_usage={},
			latency_ms=latency_ms,
			agentic_score=agentic_score,
			agentic_pass=agentic_pass,
		)

	# Persist memories after answer
	try:
		from memory.services import persist_episodic_after_answer, persist_short_term_and_rollup
		persist_episodic_after_answer(artist_id, raw_query, [], answer)
		persist_short_term_and_rollup(artist_id, raw_query, answer)
	except Exception:
		pass

	return {"text": answer, "intent": intent, "latency_ms": latency_ms, "usage": {}, "agentic_score": agentic_score, "agentic_pass": agentic_pass}


