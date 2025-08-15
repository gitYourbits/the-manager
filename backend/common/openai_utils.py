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
			return [{"id": getattr(i, "id", None)} for i in items]
		except Exception as e:
			logger.warning("list_vector_store_files failed: %s", e)
			return []

	def upload_file(self, filename: str, file_bytes: bytes, purpose: str = "assistants") -> str:
		"""Upload a file and return file_id."""
		from io import BytesIO
		buf = BytesIO(file_bytes)
		resp = self._with_retry(lambda: self._client.files.create(file=buf, purpose=purpose, filename=filename))
		return resp.id

	def attach_files_to_store(self, vector_store_id: str, file_ids: List[str]) -> None:
		self._with_retry(lambda: self._client.vector_stores.files.batch_create(vector_store_id=vector_store_id, file_ids=file_ids))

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
		tools = [{"type": "file_search"}]
		attachments = [{"vector_store_id": vid} for vid in vector_store_ids]
		kwargs: Dict[str, Any] = {
			"model": self.gen_model,
			"messages": [
				{"role": "system", "content": system},
				{"role": "user", "content": user, "attachments": attachments},
			],
			"tools": tools,
			"temperature": 0.2,
		}
		def _call():
			try:
				return self._client.chat.completions.create(**kwargs)
			except Exception as e:
				msg = str(e)
				if "temperature" in msg:
					_k = dict(kwargs)
					_k.pop("temperature", None)
					return self._client.chat.completions.create(**_k)
				raise
		resp = self._with_retry(_call)
		try:
			return resp.choices[0].message.content or ""
		except Exception:
			return ""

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


