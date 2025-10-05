from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
)


class KBIndex:
    """Thin Qdrant wrapper for document descriptions and chunks.

    Collections:
      - doc_descriptions: one point per Document with payload {document_id, owner_id, scope, title}
      - doc_chunks: one point per chunk with payload {document_id, owner_id, scope, ordinal, section}
    """

    def __init__(self) -> None:
        url = os.getenv("QDRANT_URL", "http://localhost:6333")
        api_key = os.getenv("QDRANT_API_KEY", None)
        timeout = float(os.getenv("QDRANT_TIMEOUT", "5"))
        self.client = QdrantClient(url=url, api_key=api_key, timeout=timeout)
        self.dim = int(os.getenv("EMBEDDING_DIM", "1536"))
        self.c_descriptions = os.getenv("QDRANT_COLLECTION_DESCRIPTIONS", "doc_descriptions")
        self.c_chunks = os.getenv("QDRANT_COLLECTION_CHUNKS", "doc_chunks")

    # ---- collections ----
    def ensure_collections(self) -> None:
        for name in (self.c_descriptions, self.c_chunks):
            self._ensure_collection(name)

    def _ensure_collection(self, name: str) -> None:
        try:
            exists = self.client.get_collection(name)
            if exists is not None:
                return
        except Exception:
            pass
        self.client.recreate_collection(
            collection_name=name,
            vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
        )

    # ---- upsert ----
    def upsert_description(
        self,
        *,
        document_id: str,
        owner_id: Optional[str],
        scope: str,
        title: str,
        vector: Sequence[float],
    ) -> None:
        payload = {
            "document_id": document_id,
            "owner_id": owner_id,
            "scope": scope,
            "title": title,
        }
        self.client.upsert(
            collection_name=self.c_descriptions,
            points=[PointStruct(id=document_id, vector=list(vector), payload=payload)],
        )

    def upsert_chunk(
        self,
        *,
        point_id: str,
        document_id: str,
        owner_id: Optional[str],
        scope: str,
        ordinal: int,
        section: str,
        vector: Sequence[float],
    ) -> None:
        payload = {
            "document_id": document_id,
            "owner_id": owner_id,
            "scope": scope,
            "ordinal": ordinal,
            "section": section,
        }
        self.client.upsert(
            collection_name=self.c_chunks,
            points=[PointStruct(id=point_id, vector=list(vector), payload=payload)],
        )

    # ---- search ----
    def search_descriptions(
        self,
        *,
        owner_id: Optional[str],
        scopes: Sequence[str],
        vector: Sequence[float],
        limit: int = 5,
    ) -> List[Dict[str, Any]]:
        # Scope filter: when multiple scopes, use any-of with separate conditions
        must: List[Any] = []
        if scopes:
            if len(scopes) == 1:
                must.append(FieldCondition(key="scope", match=MatchValue(value=scopes[0])))
            else:
                # Qdrant expects should-conditions for OR; put them into Filter with should
                should_scopes = [FieldCondition(key="scope", match=MatchValue(value=s)) for s in scopes]
                flt = Filter(should=should_scopes)
            
        # Owner filter (when personal scope is included)
        if owner_id:
            if 'flt' in locals() and getattr(flt, 'should', None):
                flt.must = (getattr(flt, 'must', []) or []) + [FieldCondition(key="owner_id", match=MatchValue(value=owner_id))]
            else:
                flt = Filter(must=[FieldCondition(key="owner_id", match=MatchValue(value=owner_id))] + must)
        else:
            if 'flt' not in locals():
                flt = Filter(must=must)
        try:
            res = self.client.search(collection_name=self.c_descriptions, query_vector=list(vector), limit=limit, query_filter=flt)
        except Exception:
            # Collection may not exist yet or Qdrant not ready; treat as no results
            return []
        out: List[Dict[str, Any]] = []
        for r in res:
            payload = getattr(r, "payload", {}) or {}
            out.append({
                "document_id": str(payload.get("document_id")),
                "score": float(getattr(r, "score", 0.0)),
                "title": payload.get("title", ""),
                "scope": payload.get("scope", ""),
            })
        return out

    def search_chunks(
        self,
        *,
        document_ids: Sequence[str],
        vector: Sequence[float],
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        # Filter for one or many doc_ids
        if len(document_ids) == 1:
            flt = Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=document_ids[0]))])
        else:
            flt = Filter(should=[FieldCondition(key="document_id", match=MatchValue(value=d)) for d in document_ids])
        try:
            res = self.client.search(collection_name=self.c_chunks, query_vector=list(vector), limit=limit, query_filter=flt)
        except Exception:
            # Collection may not exist yet; return no chunks
            return []
        out: List[Dict[str, Any]] = []
        for r in res:
            payload = getattr(r, "payload", {}) or {}
            out.append({
                "document_id": str(payload.get("document_id")),
                "ordinal": int(payload.get("ordinal", 0)),
                "section": payload.get("section", ""),
                "score": float(getattr(r, "score", 0.0)),
            })
        # Order by score desc then ordinal asc for stability
        out.sort(key=lambda x: (-x["score"], x["ordinal"]))
        return out


