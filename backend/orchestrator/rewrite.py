from __future__ import annotations

from typing import Dict, List

from common.openai_utils import OpenAIClient


def rewrite_query(raw: str) -> str:
	client = OpenAIClient()
	prompt = (
		"Rewrite the user query into a canonical, specific version with clarified nouns and context where reasonable. Keep it brief.\n\n"
		f"Query: {raw}"
	)
	out = client.generate(
		system_prompt="You rewrite queries into precise canonical form.",
		user_prompt=prompt,
	)
	return out.strip() or raw


def extract_slots(raw: str) -> Dict[str, str]:
	client = OpenAIClient()
	schema = {
		"name": "slot_schema",
		"schema": {
			"type": "object",
			"properties": {
				"goal": {"type": "string"},
				"timeframe": {"type": "string"},
				"budget": {"type": "string"},
				"platform": {"type": "string"},
				"constraints": {"type": "string"},
			},
			"required": [],
			"additionalProperties": False,
		},
		"strict": True,
	}
	resp = client.generate(
		system_prompt="Extract slots as JSON; omit fields you cannot infer.",
		user_prompt=f"Query: {raw}",
		json_schema=schema,
	)
	try:
		import json
		return json.loads(resp)
	except Exception:
		return {}


def decompose_subqueries(canonical: str) -> List[str]:
	client = OpenAIClient()
	prompt = (
		"Produce 3-6 short subqueries that, if answered, would improve recall and precision for the canonical query."
		" Return one per line."
	)
	out = client.generate(
		system_prompt="You are great at query decomposition.",
		user_prompt=f"Canonical: {canonical}\nSubqueries:",
	)
	lines = [l.strip("- ") for l in out.splitlines() if l.strip()]
	return lines[:6]


