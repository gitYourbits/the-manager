from __future__ import annotations

from typing import Dict, Tuple

from common.openai_utils import OpenAIClient


RUBRIC = (
	"Grade the answer on a 0-100 scale for: factual grounding from attached sources, completeness, alignment with the query, and risk flags.\n"
	"Return only JSON: {\"score\": number, \"reasons\": string}."
)


def self_grade(query: str, answer: str) -> Tuple[float, str]:
	client = OpenAIClient()
	schema = {
		"name": "grade_schema",
		"schema": {
			"type": "object",
			"properties": {
				"score": {"type": "number", "minimum": 0, "maximum": 100},
				"reasons": {"type": "string"},
			},
			"required": ["score", "reasons"],
			"additionalProperties": False,
		},
		"strict": True,
	}
	resp = client.generate(
		system_prompt=RUBRIC,
		user_prompt=f"Query: {query}\n\nAnswer: {answer}",
		json_schema=schema,
	)
	try:
		import json
		obj = json.loads(resp)
		return float(obj.get("score", 0.0)), str(obj.get("reasons", ""))
	except Exception:
		return 0.0, "grading_failed"


def heal_answer(query: str, draft: str) -> str:
	client = OpenAIClient()
	prompt = (
		"You are an agentic improver. Improve the draft answer for fidelity to sources, correctness, and completeness.\n"
		"If the draft claims facts without sources, either remove or qualify them and request missing data.\n"
		"Keep it concise and include a Sources section if available."
	)
	return client.generate(
		system_prompt=prompt,
		user_prompt=f"Query: {query}\n\nDraft: {draft}",
	)
