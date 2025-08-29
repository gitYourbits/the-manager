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
from retrieval.models import RetrievalLog
from memory.models import MemoryEntry
from memory.services import get_relevant as get_relevant_memories_service
from docs.models import Document
from accounts.models import User
from orchestrator.agentic import self_grade, heal_answer


logger = logging.getLogger(__name__)


def get_relevant_memories(artist_id: str, query: str, limit: int = 5) -> List[Dict[str, Any]]:
	qs = MemoryEntry.objects.filter(artist_id=artist_id).order_by("-salience_score", "-created_at")[:limit]
	return [{"id": str(m.id), "text": m.content, "salience": m.salience_score} for m in qs]


def _ensure_personal_store_id(artist_id: str) -> str:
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


def _vector_store_ids_for_mode(artist_id: str, mode: str) -> List[str]:
	ids: List[str] = []
	if mode in ("global", "blended"):
		# prefer DB binding for global, then settings fallback
		try:
			from docs.models import VectorStoreBinding
			binding = VectorStoreBinding.objects.filter(scope="global", owner=None).first()
			if binding:
				ids.append(binding.vector_store_id)
			elif settings.OPENAI_VECTORSTORE_GLOBAL_ID:
				ids.append(settings.OPENAI_VECTORSTORE_GLOBAL_ID)
		except Exception:
			if settings.OPENAI_VECTORSTORE_GLOBAL_ID:
				ids.append(settings.OPENAI_VECTORSTORE_GLOBAL_ID)
	if artist_id and mode in ("personal", "blended"):
		ids.append(_ensure_personal_store_id(artist_id))
	return ids


def orchestrate_answer(artist_id: str, artist_name: str, raw_query: str, persona: Dict[str, Any], mode: str = "blended", agentic: bool = False) -> Dict[str, Any]:
	t0 = time.time()
	intent = classify_intent(raw_query)
	canonical = rewrite_query(raw_query)
	logger.info("orchestrate | artist_id=%s mode=%s intent=%s raw=%s canonical=%s", artist_id, mode, intent, raw_query, canonical)

	client = OpenAIClient()
	store_ids = _vector_store_ids_for_mode(artist_id, mode)
	memories = []
	if getattr(settings, "MEMORY_ENABLED", True):
		memories = get_relevant_memories_service(artist_id, canonical, top_m=3)
		# Strengthen inclusion of most recent follow-up memory to help short acknowledgements
		try:
			recent = get_relevant_memories_service(artist_id, canonical + " follow-up", top_m=1)
			for m in recent:
				md = m.get('metadata') or {}
				if md.get('follow_up'):
					memories = [m] + memories
					break
		except Exception:
			pass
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

	# True blended: run personal first, then global, merge results (due to single-store constraints per request)
	final_answer = ""
	used_store_ids: List[str] = []
	if mode == "blended":
		# Determine single ids
		personal_ids = _vector_store_ids_for_mode(artist_id, "personal")
		global_ids = _vector_store_ids_for_mode(artist_id, "global")
		personal_id = personal_ids[-1] if personal_ids else None
		global_id = global_ids[-1] if global_ids else None
		logger.info("orchestrate | blended | personal_id=%s global_id=%s", personal_id, global_id)
		personal_text = ""
		global_text = ""
		if personal_id:
			logger.info("orchestrate | blended | querying personal_id=%s", personal_id)
			personal_text = client.respond_with_file_search(system_prompt, user_prompt, [personal_id])
			used_store_ids.append(personal_id)
		if global_id:
			logger.info("orchestrate | blended | querying global_id=%s", global_id)
			global_text = client.respond_with_file_search(system_prompt, user_prompt, [global_id])
			used_store_ids.append(global_id)
		if personal_text and global_text:
			final_answer = (
				"Personal evidence:\n" + personal_text.strip() + "\n\n" +
				"Global evidence:\n" + global_text.strip()
			)
		elif personal_text:
			final_answer = personal_text
		elif global_text:
			final_answer = global_text
		else:
			# Graceful fallback: respond as a knowledgeable manager if no evidence
			final_answer = client.generate(
				system_prompt,
				f"No personal evidence retrieved. Still answer helpfully from general music-industry knowledge. Query: {canonical}"
			)
		logger.info("orchestrate | blended | personal_chars=%s global_chars=%s final_label=%s", len(personal_text or ""), len(global_text or ""), "insufficient" if final_answer == "insufficient evidence" else "ok")
	else:
		# Non-blended: single pass using computed store_ids
		logger.info("orchestrate | single | querying stores=%s", store_ids)
		answer_single = client.respond_with_file_search(system_prompt, user_prompt, store_ids)
		if not (answer_single and answer_single.strip()):
			final_answer = client.generate(
				system_prompt,
				f"No personal evidence retrieved. Still answer helpfully from general music-industry knowledge. Query: {canonical}"
			)
		else:
			final_answer = answer_single
		used_store_ids = store_ids[:]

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

	# Always append a suggestive follow-up question and persist it as memory (do not label explicitly)
	try:
		follow_up = OpenAIClient().generate(
			system_prompt,
			"Generate ONE short, specific follow-up question that meaningfully advances the user's goal based on the above answer."
		).strip()
		if follow_up:
			final_answer = (final_answer or "").rstrip() + "\n\nIf you welcome suggestions:\n" + follow_up
			from memory.services import persist_follow_up as _persist_fup
			_persist_fup(artist_id, follow_up)
	except Exception:
		pass

	with transaction.atomic():
		RetrievalLog.objects.create(
			artist_id=artist_id,
			query=raw_query,
			intent=intent,
			used_chunks={"vector_store_ids": used_store_ids or store_ids},
			used_memories={"items": memories},
			response_summary=final_answer,
			token_usage={},
			latency_ms=latency_ms,
			agentic_score=agentic_score,
			agentic_pass=agentic_pass,
		)
	logger.info("orchestrate | done | latency_ms=%s used_store_ids=%s answer_chars=%s", latency_ms, used_store_ids or store_ids, len(final_answer or ""))

	# Persist memories after answer
	try:
		from memory.services import persist_episodic_after_answer, persist_short_term_and_rollup
		persist_episodic_after_answer(artist_id, raw_query, [], final_answer)
		persist_short_term_and_rollup(artist_id, raw_query, final_answer)
	except Exception:
		pass

	return {"text": final_answer, "answer": final_answer, "intent": intent, "latency_ms": latency_ms, "usage": {}, "agentic_score": agentic_score, "agentic_pass": agentic_pass}


def orchestrate_answer_stream(artist_id: str, artist_name: str, raw_query: str, persona: Dict[str, Any], mode: str = "blended"):
	"""Yield answer chunks while mirroring orchestrate_answer logic, then persist logs/memories.

	Yields plain text chunks intended to be wrapped by an SSE response.
	"""
	start_time = time.time()
	intent = classify_intent(raw_query)
	canonical = rewrite_query(raw_query)
	logger.info("orchestrate_stream | artist_id=%s mode=%s intent=%s raw=%s canonical=%s", artist_id, mode, intent, raw_query, canonical)

	client = OpenAIClient()
	store_ids = _vector_store_ids_for_mode(artist_id, mode)
	memories = []
	if getattr(settings, "MEMORY_ENABLED", True):
		memories = get_relevant_memories_service(artist_id, canonical, top_m=3)
	logger.info("orchestrate_stream | stores_resolved=%s memories=%s", store_ids, [m.get("id") for m in memories])

	system_prompt = build_system_prompt(artist_name, persona)

	def _slice_memory_text(text: str, budget: int) -> str:
		if not text:
			return ""
		if budget <= 0 or len(text) <= budget:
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
		f"Query: {canonical}\n\nUse the attached vector stores to find evidence. Cite sources at the end." + mem_block
	)

	final_answer_parts: List[str] = []
	used_store_ids: List[str] = []

	def _stream_from_store(vsid: str):
		for delta in client.iter_file_search(system_prompt, user_prompt, [vsid]):
			final_answer_parts.append(str(delta))
			yield str(delta)

	if mode == "blended":
		personal_ids = _vector_store_ids_for_mode(artist_id, "personal")
		global_ids = _vector_store_ids_for_mode(artist_id, "global")
		personal_id = personal_ids[-1] if personal_ids else None
		global_id = global_ids[-1] if global_ids else None
		logger.info("orchestrate_stream | blended | personal_id=%s global_id=%s", personal_id, global_id)
		if personal_id:
			used_store_ids.append(personal_id)
			yield "Personal evidence:\n"
			yield from _stream_from_store(personal_id)
		if global_id:
			used_store_ids.append(global_id)
			yield "\n\nGlobal evidence:\n"
			yield from _stream_from_store(global_id)
	else:
		# Single pass
		logger.info("orchestrate_stream | single | stores=%s", store_ids)
		for sid in store_ids[-1:]:
			used_store_ids.append(sid)
			yield from _stream_from_store(sid)

	# Follow-up at the end (not streamed from model while composing main answer)
	try:
		follow_up = OpenAIClient().generate(
			system_prompt,
			"Generate ONE short, specific follow-up question that meaningfully advances the user's goal based on the above answer."
		).strip()
		if follow_up:
			msg = "\n\nIf you welcome suggestions:\n" + follow_up
			final_answer_parts.append(msg)
			yield msg
	except Exception:
		pass

	latency_ms = int((time.time() - start_time) * 1000)
	final_answer = "".join(final_answer_parts).strip()
	# Persist logs and memories
	try:
		with transaction.atomic():
			RetrievalLog.objects.create(
				artist_id=artist_id,
				query=raw_query,
				intent=intent,
				used_chunks={"vector_store_ids": used_store_ids or store_ids},
				used_memories={"items": memories},
				response_summary=final_answer,
				token_usage={},
				latency_ms=latency_ms,
			)
		from memory.services import persist_episodic_after_answer, persist_short_term_and_rollup
		persist_episodic_after_answer(artist_id, raw_query, [], final_answer)
		persist_short_term_and_rollup(artist_id, raw_query, final_answer)
	except Exception:
		pass
	logger.info("orchestrate_stream | done | latency_ms=%s used_store_ids=%s answer_chars=%s", latency_ms, used_store_ids or store_ids, len(final_answer or ""))


