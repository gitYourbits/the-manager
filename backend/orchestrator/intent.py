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
                },
                "needs_full_document": {
                    "type": "boolean",
                    "description": "True if the query requires complete document context (rewrite, summarize entire doc, analyze full structure)"
                }
            },
            "required": ["intent", "needs_full_document"],
            "additionalProperties": False,
        },
        "strict": True,
    }
    out = client.generate(
        system_prompt=(
            "Classify the user query's primary intent and determine if it needs full document context."
            " Use 'rewrite_transform_document' for: rewrite, transform, restructure, refactor entire documents."
            " Set 'needs_full_document' to true for: rewrite queries, full document summaries, complete document analysis,"
            " structural changes, or when the user asks to 'rewrite this document' or similar."
            " Return only JSON."
        ),
        user_prompt=f"Query: {text}",
        json_schema=schema,
    )
    try:
        import json
        result = json.loads(out)
        intent = (result.get("intent") or "unknown").lower()
        needs_full_doc = result.get("needs_full_document", False)
        return intent, needs_full_doc
    except Exception:
        return "unknown", False

