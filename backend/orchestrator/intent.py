from __future__ import annotations

from common.openai_utils import OpenAIClient


def classify_intent(text: str) -> str:
    client = OpenAIClient()
    schema = {
        "name": "intent_schema",
        "schema": {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": [
                        "info",
                        "plan",
                        "negotiation_advice",
                        "contract_review",
                        "promo_strategy",
                        "schedule_action",
                        "diagnostic",
                        "creative_feedback",
                        "rewrite_transform_document",
                        "unknown"
                    ]
                }
            },
            "required": ["intent"],
            "additionalProperties": False,
        },
        "strict": True,
    }
    out = client.generate(
        system_prompt=(
            "Classify the user query's primary intent."
            " Use 'rewrite_transform_document' only when the user wants to rewrite, transform,"
            " restructure, or refactor an existing document as a whole (not just answer about it)."
            " Return only JSON."
        ),
        user_prompt=f"Query: {text}",
        json_schema=schema,
    )
    try:
        import json
        return (json.loads(out).get("intent") or "unknown").lower()
    except Exception:
        return "unknown"

