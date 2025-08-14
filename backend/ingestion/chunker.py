from __future__ import annotations

from typing import Dict, Iterable, List

try:
    import tiktoken
except Exception:  # pragma: no cover - optional in tests
    tiktoken = None  # type: ignore


def chunk_text(text: str, max_tokens: int = 800, overlap_tokens: int = 200, model: str = "text-embedding-3-large") -> List[Dict]:
    if not text:
        return []
    if tiktoken is None:
        # naive fallback by characters if tokenizer missing
        step_chars = max(2000, max_tokens * 3)  # rough char window
        overlap_chars = int(step_chars * (overlap_tokens / max(max_tokens, 1)))
        step = max(1, step_chars - overlap_chars)
        chunks = []
        start = 0
        idx = 0
        while start < len(text):
            end = min(len(text), start + step_chars)
            piece = text[start:end]
            chunks.append({
                "index": idx,
                "text": piece,
                "start_offset": start,
                "end_offset": end,
            })
            idx += 1
            start += step
        return chunks

    enc = tiktoken.encoding_for_model(model)
    tokens = enc.encode(text)
    chunks: List[Dict] = []
    idx = 0
    pos = 0
    step = max_tokens - overlap_tokens
    while pos < len(tokens):
        window = tokens[pos : pos + max_tokens]
        piece = enc.decode(window)
        # approximate char offsets by re-encoding slice positions
        start_offset = len(enc.decode(tokens[:pos]))
        end_offset = start_offset + len(piece)
        chunks.append({
            "index": idx,
            "text": piece,
            "start_offset": start_offset,
            "end_offset": end_offset,
        })
        idx += 1
        pos += step
    return chunks


