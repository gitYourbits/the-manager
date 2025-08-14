from __future__ import annotations

from typing import Dict, List

import spacy

_NLP = None


def get_nlp():
    global _NLP
    if _NLP is not None:
        return _NLP
    try:
        _NLP = spacy.load("en_core_web_lg")
        return _NLP
    except Exception:
        try:
            _NLP = spacy.load("en_core_web_sm")
            return _NLP
        except Exception:
            _NLP = None
            return None


def extract_entities(text: str) -> List[Dict]:
    nlp = get_nlp()
    if nlp is None:
        return []
    doc = nlp(text)
    entities = []
    for ent in doc.ents:
        entities.append({
            "text": ent.text,
            "label": ent.label_,
            "start_char": ent.start_char,
            "end_char": ent.end_char,
        })
    return entities


