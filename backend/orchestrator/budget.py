from __future__ import annotations

from typing import Dict

from django.conf import settings


def count_tokens(text: str) -> int:
    try:
        import tiktoken  # type: ignore
        enc = tiktoken.encoding_for_model(getattr(settings, "GEN_MODEL", "gpt-4o"))
        return len(enc.encode(text or ""))
    except Exception:
        return max(1, len((text or "").split()))


def allocate(total_tokens: int | None = None, evidence_frac: float = 0.6, memory_frac: float = 0.2) -> Dict[str, int]:
    """Return token budgets for evidence and memories; remainder for prompts/output.

    Fractions are soft targets. We floor at zero and round to ints.
    """
    total = int(total_tokens or int(getattr(settings, "GEN_TOTAL_BUDGET_TOKENS", 6000)))
    ev = max(0, int(total * evidence_frac))
    mem = max(0, int(total * memory_frac))
    return {"total": total, "evidence": ev, "memories": mem}


