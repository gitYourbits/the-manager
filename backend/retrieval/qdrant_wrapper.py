from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

import qdrant_client
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from django.conf import settings


def get_qdrant_client() -> QdrantClient:
    url = os.getenv("QDRANT_URL", getattr(settings, "QDRANT_URL", "http://localhost:6333"))
    api_key = os.getenv("QDRANT_API_KEY", getattr(settings, "QDRANT_API_KEY", None))
    if api_key:
        return QdrantClient(url=url, api_key=api_key)
    return QdrantClient(url=url)


def ensure_collection(name: str, vector_size: int, distance: str = "Cosine") -> None:
    client = get_qdrant_client()
    try:
        info = client.get_collection(name)
        # Validate vector size; recreate if mismatch
        try:
            current = info.config.params.vectors
            current_size = getattr(current, 'size', None) if not isinstance(current, dict) else current.get('size')
        except Exception:
            current_size = None
        if current_size and int(current_size) == int(vector_size):
            return
        # Recreate with correct size
        client.recreate_collection(
            collection_name=name,
            vectors_config=qmodels.VectorParams(size=vector_size, distance=qmodels.Distance.COSINE),
        )
        return
    except Exception:
        # Create only if missing; do NOT delete existing collection
        client.create_collection(
            collection_name=name,
            vectors_config=qmodels.VectorParams(size=vector_size, distance=qmodels.Distance.COSINE),
        )


def upsert_points(
    collection: str,
    vectors: List[List[float]],
    payloads: List[Dict[str, Any]],
    ids: Optional[List[str]] = None,
) -> None:
    client = get_qdrant_client()
    # Use PointStructs for compatibility across client versions
    if not vectors:
        return
    pts: List[qmodels.PointStruct] = []
    for i, vec in enumerate(vectors):
        pid = ids[i] if ids and i < len(ids) else None
        payload = payloads[i] if i < len(payloads) else {}
        # Only include id if provided (None id can cause 400)
        if pid is not None:
            pts.append(qmodels.PointStruct(id=pid, vector=vec, payload=payload))
        else:
            pts.append(qmodels.PointStruct(vector=vec, payload=payload))
    client.upsert(collection_name=collection, points=pts, wait=True)


def search(
    collection: str,
    query_vector: List[float],
    top_k: int = 5,
    filters: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    client = get_qdrant_client()
    flt = None
    if filters:
        must = []
        for key, value in filters.items():
            must.append(qmodels.FieldCondition(key=key, match=qmodels.MatchValue(value=value)))
        flt = qmodels.Filter(must=must)
    try:
        res = client.search(
            collection_name=collection,
            query_vector=query_vector,
            limit=top_k,
            query_filter=flt,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as e:
        # Graceful: missing collection or any search failure returns empty list
        return []
    out = []
    for r in res:
        out.append({
            "id": r.id,
            "score": r.score,
            "payload": r.payload,
        })
    return out


