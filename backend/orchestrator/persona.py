from __future__ import annotations

import json
from typing import Any, Dict


def build_system_prompt(artist: str, persona: Dict[str, Any]) -> str:
    persona_json = json.dumps(persona, ensure_ascii=False)
    return (
        f"You are the personal manager for {artist}. Persona: {persona_json}.\n"
        "Use only retrieved evidence unless explicitly noted; cite sources with doc_id and offsets.\n"
        "Flag risks clearly; ask for confirmation before commitments beyond the risk threshold.\n"
    )


