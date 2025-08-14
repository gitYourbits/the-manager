from __future__ import annotations

from typing import List
import json

from common.openai_utils import OpenAIClient

INTENTS: List[str] = [
    "info",
    "plan",
    "negotiation_advice",
    "contract_review",
    "promo_strategy",
    "schedule_action",
    "diagnostic",
    "creative_feedback",
]


def classify_intent(raw_query: str) -> str:
    client = OpenAIClient()
    schema = {
        "name": "intent_schema",
        "schema": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": INTENTS},
            },
            "required": ["intent"],
            "additionalProperties": False,
        },
        "strict": True,
    }
    out = client.generate(
        system_prompt="Classify the user's request into one of the allowed intents.",
        user_prompt=raw_query,
        json_schema=schema,
    )
    try:
        data = json.loads(out)
        val = str(data.get("intent", "info"))
        return val if val in INTENTS else "info"
    except Exception:
        return "info"

