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
    - Generation via Responses API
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

        self.embedding_model = embedding_model or os.getenv("EMBEDDING_MODEL", "text-embedding-3-large")
        self.gen_model = gen_model or os.getenv("GEN_MODEL", "gpt-4o")
        self.max_retries = max_retries
        self.initial_backoff_sec = initial_backoff_sec
        self.batch_size = batch_size

        self._client = OpenAI(api_key=self.api_key)

    # ---------- public API ----------
    def embed(self, text: _Text) -> List[List[float]]:
        """
        Generate embeddings for a string or list of strings.
        - Handles batching
        - Retries on transient failures
        Returns: list of vectors (one per input string). If a single string
        is passed in, returns a single-length list with one vector.
        """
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

            # usage logging
            usage = getattr(resp, "usage", None)
            if usage:
                logger.info(
                    "embeddings usage | prompt_tokens=%s total_tokens=%s",
                    getattr(usage, "prompt_tokens", None),
                    getattr(usage, "total_tokens", None),
                )

        return all_vectors

    def classify_intent(self, text: str) -> str:
        """
        Classify the intent of the user query.
        Returns lowercased string label. Uses Responses API with a JSON schema to constrain.
        """
        schema = {
            "name": "intent_schema",
            "schema": {
                "type": "object",
                "properties": {
                    "intent": {
                        "type": "string",
                        "enum": ["personal", "global", "hybrid", "unknown"],
                    }
                },
                "required": ["intent"],
                "additionalProperties": False,
            },
            "strict": True,
        }
        resp = self.generate(
            system_prompt=(
                "You classify a query intent as 'personal', 'global', or 'hybrid'.\n"
                "If unsure, output 'unknown'. Return only JSON conforming to the schema."
            ),
            user_prompt=f"Query: {text}",
            json_schema=schema,
        )
        # Expect a JSON string
        try:
            import json

            data = json.loads(resp)
            intent = str(data.get("intent", "unknown")).lower()
            if intent not in {"personal", "global", "hybrid", "unknown"}:
                return "unknown"
            return intent
        except Exception:
            return "unknown"

    def rerank(self, query: str, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        LLM-based reranking: returns list of candidates with added fields:
        - score (0-100)
        - justification (str)
        Uses Responses API to score each candidate.
        """
        normalized: List[Dict[str, Any]] = []
        for idx, c in enumerate(candidates):
            cid = c.get("id", idx)
            text = c.get("text") or c.get("chunk") or c.get("content") or ""
            normalized.append({"id": cid, "text": text, **c})

        schema = {
            "name": "rerank_schema",
            "schema": {
                "type": "object",
                "properties": {
                    "results": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"oneOf": [{"type": "string"}, {"type": "integer"}]},
                                "score": {"type": "number", "minimum": 0, "maximum": 100},
                                "justification": {"type": "string"},
                            },
                            "required": ["id", "score", "justification"],
                            "additionalProperties": True,
                        },
                    }
                },
                "required": ["results"],
                "additionalProperties": False,
            },
            "strict": True,
        }

        items_repr = "\n\n".join([f"ID: {r['id']}\nTEXT: {r['text']}" for r in normalized])
        prompt = (
            "You are a cross-encoder reranker. Score each candidate from 0 to 100 for relevance to the query.\n"
            "Provide a brief justification. Return JSON only.\n\n"
            f"Query: {query}\n\nCandidates:\n{items_repr}"
        )
        raw = self.generate(
            system_prompt="You return only JSON conforming to the provided schema.",
            user_prompt=prompt,
            json_schema=schema,
        )
        try:
            import json

            out = json.loads(raw)
            result_map = {r["id"]: r for r in out.get("results", [])}
            enriched = []
            for r in normalized:
                scored = result_map.get(r["id"], {"score": 0, "justification": ""})
                enriched.append({**r, "score": scored.get("score", 0), "justification": scored.get("justification", "")})
            # sort desc by score
            enriched.sort(key=lambda x: x.get("score", 0), reverse=True)
            return enriched
        except Exception:
            return normalized

    def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Optional[List[Dict[str, Any]]] = None,
        json_schema: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Call Chat Completions API for robust compatibility across SDK versions.
        If json_schema is provided, instruct the model to return ONLY JSON matching the schema.
        """
        sys = system_prompt
        if json_schema:
            try:
                import json as _json
                sys = (
                    system_prompt
                    + "\n\nReturn ONLY valid JSON that matches this schema (no extra text): "
                    + _json.dumps(json_schema.get("schema", {}))
                )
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
                # Fallback: remove temperature if model does not support it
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

    def generate_with_usage(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Optional[List[Dict[str, Any]]] = None,
        json_schema: Optional[Dict[str, Any]] = None,
    ) -> tuple[str, Dict[str, Any]]:
        sys = system_prompt
        if json_schema:
            try:
                import json as _json
                sys = (
                    system_prompt
                    + "\n\nReturn ONLY valid JSON that matches this schema (no extra text): "
                    + _json.dumps(json_schema.get("schema", {}))
                )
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
        """Retry wrapper with exponential backoff and jitter."""
        attempt = 0
        last_exc: Optional[BaseException] = None
        while attempt < self.max_retries:
            try:
                return func()
            except Exception as exc:  # Broad except ok for transport resiliency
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


