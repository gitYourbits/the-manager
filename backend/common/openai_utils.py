import os
import time
import math
import random
import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from openai import OpenAI

try:
	import tiktoken
except Exception:  # pragma: no cover - optional at runtime
	tiktoken = None  # type: ignore


logger = logging.getLogger(__name__)


_Text = Union[str, Sequence[str]]


class OpenAIClient:
	"""
	Centralized, resilient OpenAI client.

	- Embeddings via Embeddings API
	- Generation via Chat Completions API
	- Vector Store and Files helpers (create, upload, attach)
	- File Search via tools/attachments
	- Retries with exponential backoff + jitter
	- Basic token usage logging
	"""

	def __init__(
		self,
		api_key: Optional[str] = None,
		embedding_model: Optional[str] = None,
		gen_model: Optional[str] = None,
		max_retries: int = 3,
		initial_backoff_sec: float = 0.5,
		batch_size: int = 64,
	) -> None:
		self.api_key = api_key or os.getenv("OPENAI_API_KEY", "")
		if not self.api_key:
			logger.warning("OPENAI_API_KEY is empty; OpenAI calls will fail.")

		self.embedding_model = embedding_model or os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
		self.gen_model = gen_model or os.getenv("GEN_MODEL", "gpt-4o")
		# Assistants API supports a subset of models. Allow override; default to gen_model or gpt-4o
		self.assistants_model = os.getenv("ASSISTANTS_MODEL", self.gen_model)
		self.max_retries = max_retries
		self.initial_backoff_sec = initial_backoff_sec
		self.batch_size = batch_size

		self._client = OpenAI(api_key=self.api_key)

	# ---------- Vector store helpers ----------
	def ensure_vector_store(self, name: str) -> str:
		"""Create or fetch a vector store by name. Returns vector_store_id."""
		# OpenAI doesn't provide name lookup directly; we cache ID in env/DB.
		# This method assumes caller persists returned id.
		vs = self._with_retry(lambda: self._client.vector_stores.create(name=name))
		return vs.id

	def list_vector_stores(self, limit: int = 5) -> List[Dict[str, Any]]:
		"""List vector stores."""
		try:
			resp = self._with_retry(lambda: self._client.vector_stores.list(limit=limit))
			items = getattr(resp, "data", []) or []
			return [{"id": getattr(i, "id", None), "name": getattr(i, "name", None)} for i in items]
		except Exception as e:
			logger.warning("list_vector_stores failed: %s", e)
			return []

	def list_vector_store_files(self, vector_store_id: str, limit: int = 5) -> List[Dict[str, Any]]:
		"""List files in a vector store."""
		try:
			resp = self._with_retry(lambda: self._client.vector_stores.files.list(vector_store_id=vector_store_id, limit=limit))
			items = getattr(resp, "data", []) or []
			# Include status to clarify whether entries are active, cancelled, or deleted but still visible due to eventual consistency
			return [
				{
					"id": getattr(i, "id", None),
					"status": getattr(i, "status", None),
				}
				for i in items
			]
		except Exception as e:
			logger.warning("list_vector_store_files failed: %s", e)
			return []

	def file_exists(self, file_id: str) -> bool:
		"""Return True if file exists; False if 404/not found. No retries, no warnings on expected 404s."""
		try:
			# Direct call to avoid noisy retries/backoff for diagnostics
			resp = self._client.files.retrieve(file_id)
			return bool(getattr(resp, "id", None))
		except Exception as e:
			msg = str(e).lower()
			if "404" in msg or "not found" in msg or "no such file" in msg:
				return False
			# Unknown/transient error – conservatively treat as exists to avoid hiding valid entries
			logger.debug("files.retrieve non-404 error (treating as exists): %s", e)
			return True

	def upload_file(self, filename: str, file_bytes: bytes, purpose: str = "assistants") -> str:
		"""Upload a file and return file_id."""
		from io import BytesIO
		buf = BytesIO(file_bytes)
		# Some SDK versions don't accept a filename kwarg; attach name to the buffer for mime detection
		try:
			setattr(buf, "name", filename)
		except Exception:
			pass
		resp = self._with_retry(lambda: self._client.files.create(file=buf, purpose=purpose))
		return resp.id

	def attach_files_to_store(self, vector_store_id: str, file_ids: List[str]) -> None:
		for fid in file_ids:
			self._with_retry(lambda: self._client.vector_stores.files.create(vector_store_id=vector_store_id, file_id=fid))

	def detach_file_from_store(self, vector_store_id: str, file_id: str) -> None:
		try:
			self._with_retry(lambda: self._client.vector_stores.files.delete(vector_store_id=vector_store_id, file_id=file_id))
		except Exception as e:
			logger.warning("detach_file_from_store failed: %s", e)

	def delete_file(self, file_id: str) -> None:
		try:
			self._with_retry(lambda: self._client.files.delete(file_id))
		except Exception as e:
			logger.warning("delete_file failed: %s", e)

	# ---------- File Search via Chat tools ----------
	def respond_with_file_search(self, system: str, user: str, vector_store_ids: List[str]) -> str:
		"""Use Responses API File Search; fallback to Assistants Threads/Runs when needed."""
		# Primary: Responses API with tool_resources.file_search.vector_store_ids
		# Some orgs/APIs accept only a single vector store id per request. Prefer personal store when blended.
		selected_ids = vector_store_ids[-1:] if vector_store_ids else []
		logger.info("openai.respond_with_file_search | attempting responses | store_ids=%s selected=%s", vector_store_ids, selected_ids)
		base_kwargs: Dict[str, Any] = {
			"model": self.gen_model,
			"instructions": system,
			"input": [
				{"role": "user", "content": [{"type": "input_text", "text": user}]}
			],
			"tools": [{"type": "file_search"}],
			"tool_choice": "auto",
		}
		# First try: top-level tool_resources (newer SDKs)
		try:
			kwargs1 = dict(base_kwargs)
			kwargs1["tool_resources"] = {"file_search": {"vector_store_ids": selected_ids}}
			resp = self._client.responses.create(**kwargs1)
			txt = getattr(resp, "output_text", None)
			if txt:
				logger.info("openai.respond_with_file_search | responses_success | chars=%s", len(txt or ""))
				return txt
			outputs = getattr(resp, "output", None) or []
			if outputs:
				first = outputs[0]
				content = getattr(first, "content", None) or []
				if content and getattr(content[0], "type", "") == "output_text":
					value = getattr(getattr(content[0], "text", None), "value", "")
					logger.info("openai.respond_with_file_search | responses_success_output | chars=%s", len(value or ""))
					return value or ""
		except Exception as e:
			msg = str(e)
			logger.warning("openai.respond_with_file_search | responses_primary_failed | error=%s", msg)
			# Second try: pass via extra_body to support older SDKs exposing raw body
			try:
				kwargs2 = dict(base_kwargs)
				kwargs2["extra_body"] = {"tool_resources": {"file_search": {"vector_store_ids": selected_ids}}}
				resp = self._client.responses.create(**kwargs2)
				txt = getattr(resp, "output_text", None)
				if txt:
					logger.info("openai.respond_with_file_search | responses_success_extra | chars=%s", len(txt or ""))
					return txt
				outputs = getattr(resp, "output", None) or []
				if outputs:
					first = outputs[0]
					content = getattr(first, "content", None) or []
					if content and getattr(content[0], "type", "") == "output_text":
						value = getattr(getattr(content[0], "text", None), "value", "")
						logger.info("openai.respond_with_file_search | responses_success_output_extra | chars=%s", len(value or ""))
						return value or ""
			except Exception as e2:
				logger.warning("openai.respond_with_file_search | responses_failed_both | error=%s", e2)
				# Continue to Assistants fallback below
			try:
				assistants_client = getattr(self._client, "assistants", None) or getattr(self._client, "beta").assistants
				assistant = self._with_retry(lambda: assistants_client.create(
					model=self.assistants_model,
					name="rag_assistant",
					instructions=system,
					tools=[{"type": "file_search"}],
					tool_resources={"file_search": {"vector_store_ids": selected_ids}},
				))
				threads_client = getattr(self._client, "threads", None)
				if threads_client is None:
					threads_client = getattr(self._client, "beta").threads
				thread = self._with_retry(lambda: threads_client.create())
				messages_client = getattr(threads_client, "messages")
				# Include explicit file_search tool call and vector stores if supported
				self._with_retry(lambda: messages_client.create(
					thread_id=thread.id,
					role="user",
					content=user,
				))
				runs_client = getattr(threads_client, "runs")
				run = self._with_retry(lambda: runs_client.create(thread_id=thread.id, assistant_id=assistant.id))
				# Poll for completion
				for _ in range(60):
					status = getattr(run, "status", "")
					if status in {"completed", "failed", "cancelled", "expired"}:
						break
					import time as _t
					_t.sleep(1.0)
					run = self._with_retry(lambda: runs_client.retrieve(thread_id=thread.id, run_id=run.id))
				# Fetch messages
				msgs = self._with_retry(lambda: messages_client.list(thread_id=thread.id))
				data = getattr(msgs, "data", []) or []
				for m in data:
					if getattr(m, "role", "") == "assistant":
						parts = getattr(m, "content", []) or []
						for p in parts:
							if getattr(p, "type", "") in {"text", "output_text"}:
								text_obj = getattr(p, "text", None)
								if text_obj is not None:
									val = getattr(text_obj, "value", None) or getattr(text_obj, "annotations", None)
									if isinstance(val, str):
										logger.info("openai.respond_with_file_search | assistants_success | chars=%s", len(val or ""))
										return val
			except Exception:
				pass
		# Final fallback: plain generate without file_search
		logger.warning("openai.respond_with_file_search | falling_back_to_generate")
		return self.generate(system, user)

	def iter_file_search(self, system: str, user: str, vector_store_ids: List[str]):
		"""Yield text deltas using Responses API streaming; gracefully fall back to one-shot.

		This yields plain text chunks (not SSE-framed). Callers can wrap as needed.
		"""
		# Prefer a single store id to satisfy APIs that restrict to 1 per call
		selected_ids = vector_store_ids[-1:] if vector_store_ids else []
		try:
			responses_obj = getattr(self._client, "responses")
			stream_client = getattr(responses_obj, "stream")
			resp_stream = stream_client(
				model=self.gen_model,
				instructions=system,
				input=[{"role": "user", "content": [{"type": "input_text", "text": user}]}],
				tools=[{"type": "file_search"}],
				tool_choice="auto",
				attachments=[{"vector_store_id": vid} for vid in selected_ids],
			)
			for event in resp_stream:
				etype = getattr(event, "type", "") or ""
				# Primary text deltas (SDKs may emit different names)
				delta = getattr(event, "delta", None)
				if delta:
					# Some deltas arrive with etype 'response.output_text.delta' or 'response.delta'
					yield str(delta)
					continue
				# Some SDKs emit structured content on generic 'response.delta'
				if etype.startswith("response"):
					data = getattr(event, "data", None)
					# Try best-effort extraction of text
					try:
						if isinstance(data, str) and data:
							yield data
							continue
						content = getattr(data, "output_text", None) or getattr(data, "content", None)
						if isinstance(content, str) and content:
							yield content
							continue
					except Exception:
						pass
				# Explicit error/event
				if etype == "response.error":
					err = getattr(event, "error", None)
					raise Exception(str(err))
			# Ensure the stream is fully consumed and closed
			try:
				_ = getattr(resp_stream, "get_final_response", lambda: None)()
			except Exception:
				pass
		except Exception as e:
			# Fall back to non-streaming one-shot path so users still get an answer
			logger.warning("iter_file_search streaming failed; falling back to one-shot: %s", e)
			text = self.respond_with_file_search(system, user, vector_store_ids)
			if text:
				yield text

	# ---------- embeddings / generate (existing) ----------
	def embed(self, text: _Text) -> List[List[float]]:
		inputs: List[str]
		if isinstance(text, str):
			inputs = [text]
		else:
			inputs = list(text)
		all_vectors: List[List[float]] = []
		for start in range(0, len(inputs), max(1, self.batch_size)):
			batch = inputs[start : start + self.batch_size]
			resp = self._with_retry(
				lambda: self._client.embeddings.create(model=self.embedding_model, input=batch)
			)
			all_vectors.extend([d.embedding for d in resp.data])
			usage = getattr(resp, "usage", None)
			if usage:
				logger.info("embeddings usage | prompt_tokens=%s total_tokens=%s", getattr(usage, "prompt_tokens", None), getattr(usage, "total_tokens", None))
		return all_vectors

	def generate(self, system_prompt: str, user_prompt: str, tools: Optional[List[Dict[str, Any]]] = None, json_schema: Optional[Dict[str, Any]] = None) -> str:
		sys = system_prompt
		if json_schema:
			try:
				import json as _json
				sys = system_prompt + "\n\nReturn ONLY valid JSON that matches this schema (no extra text): " + _json.dumps(json_schema.get("schema", {}))
			except Exception:
				pass
		kwargs: Dict[str, Any] = {
			"model": self.gen_model,
			"messages": [
				{"role": "system", "content": sys},
				{"role": "user", "content": user_prompt},
			],
			"temperature": 0.2,
		}
		if tools:
			kwargs["tools"] = tools
		def _call():
			try:
				return self._client.chat.completions.create(**kwargs)
			except Exception as e:
				msg = str(e)
				if "Unsupported value: 'temperature'" in msg or "param': 'temperature'" in msg:
					_k = dict(kwargs)
					_k.pop("temperature", None)
					return self._client.chat.completions.create(**_k)
				raise
		resp = self._with_retry(_call)
		try:
			return resp.choices[0].message.content or ""
		except Exception:
			return ""

	def generate_with_usage(self, system_prompt: str, user_prompt: str, tools: Optional[List[Dict[str, Any]]] = None, json_schema: Optional[Dict[str, Any]] = None) -> tuple[str, Dict[str, Any]]:
		sys = system_prompt
		if json_schema:
			try:
				import json as _json
				sys = system_prompt + "\n\nReturn ONLY valid JSON that matches this schema (no extra text): " + _json.dumps(json_schema.get("schema", {}))
			except Exception:
				pass
		kwargs: Dict[str, Any] = {
			"model": self.gen_model,
			"messages": [
				{"role": "system", "content": sys},
				{"role": "user", "content": user_prompt},
			],
			"temperature": 0.2,
		}
		if tools:
			kwargs["tools"] = tools
		def _call():
			try:
				return self._client.chat.completions.create(**kwargs)
			except Exception as e:
				msg = str(e)
				if "Unsupported value: 'temperature'" in msg or "param': 'temperature'" in msg:
					_k = dict(kwargs)
					_k.pop("temperature", None)
					return self._client.chat.completions.create(**_k)
				raise
		resp = self._with_retry(_call)
		text = ""
		try:
			text = resp.choices[0].message.content or ""
		except Exception:
			text = ""
		usage_obj = getattr(resp, "usage", None)
		usage: Dict[str, Any] = {}
		if usage_obj:
			usage = {
				"input_tokens": getattr(usage_obj, "prompt_tokens", None),
				"output_tokens": getattr(usage_obj, "completion_tokens", None),
				"total_tokens": getattr(usage_obj, "total_tokens", None),
			}
		return text, usage

	# ---------- internals ----------
	def _with_retry(self, func):
		attempt = 0
		last_exc: Optional[BaseException] = None
		while attempt < self.max_retries:
			try:
				return func()
			except Exception as exc:
				last_exc = exc
				sleep_s = self._backoff(attempt)
				logger.warning("OpenAI call failed (attempt %s/%s): %s; sleeping %.2fs", attempt + 1, self.max_retries, exc, sleep_s)
				time.sleep(sleep_s)
				attempt += 1
		assert last_exc is not None
		raise last_exc

	def _backoff(self, attempt: int) -> float:
		base = self.initial_backoff_sec * (2 ** attempt)
		jitter = random.uniform(0, base * 0.25)
		return min(base + jitter, 10.0)


