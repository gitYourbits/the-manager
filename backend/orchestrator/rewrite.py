from __future__ import annotations

from typing import Optional
import json
import logging

from common.openai_utils import OpenAIClient

logger = logging.getLogger(__name__)


def rewrite_query(query: str) -> str:
    """Canonicalize a user query using LLM. Falls back to input on error."""
    client = OpenAIClient()
    schema = {
        "name": "rewrite_schema",
        "schema": {
            "type": "object",
            "properties": {
                "canonical_query": {"type": "string"}
            },
            "required": ["canonical_query"],
            "additionalProperties": False,
        },
        "strict": True,
    }
    try:
        raw = client.generate(
            system_prompt=(
                "Rewrite the user query into a concise, self-contained canonical form that preserves intent. "
                "Return JSON only per schema."
            ),
            user_prompt=query,
            json_schema=schema,
        )
        data = json.loads(raw)
        cq = str(data.get("canonical_query", "")).strip()
        return cq or query
    except Exception as exc:  # pragma: no cover - resiliency
        logger.warning("rewrite_query fallback due to error: %s", exc)
        return query


