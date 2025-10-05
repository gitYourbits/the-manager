from __future__ import annotations

import os
import hashlib
import uuid as uuid_lib
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
)


def _make_point_id(id_str: str) -> Union[str, int]:
    """Convert string to valid Qdrant point ID (UUID or int).
    
    Qdrant accepts:
    - UUID objects (or UUID strings in proper format)
    - Unsigned integers
    
    We try to parse as UUID first, fallback to int hash.
    """
    # Try to parse as UUID
    try:
        parsed = uuid_lib.UUID(id_str)
        return str(parsed)  # Return as UUID string
    except (ValueError, AttributeError):
        pass
    
    # Fallback: hash to positive integer
    hash_bytes = hashlib.md5(id_str.encode()).digest()
    # Take first 8 bytes, convert to int, ensure positive
    return int.from_bytes(hash_bytes[:8], byteorder='big', signed=False)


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
        import logging
        logging.info(f"ensure_collections called for: {self.c_descriptions}, {self.c_chunks}")
        for name in (self.c_descriptions, self.c_chunks):
            self._ensure_collection(name)
        logging.info(f"ensure_collections completed successfully")

    def _ensure_collection(self, name: str) -> None:
        """Ensure collection exists with correct vector dimension.
        
        If collection exists but has wrong dimension, recreate it.
        """
        import logging
        try:
            existing = self.client.get_collection(name)
            if existing:
                # Check if dimensions match
                existing_dim = existing.config.params.vectors.size
                if existing_dim != self.dim:
                    logging.warning(
                        f"Qdrant collection {name} has wrong dimension "
                        f"(existing={existing_dim}, expected={self.dim}). Recreating..."
                    )
                    self.client.delete_collection(name)
                else:
                    logging.info(f"Qdrant collection {name} already exists with correct dim={self.dim}")
                    # Ensure payload indexes exist even for existing collections
                    self._ensure_payload_indexes(name)
                    return  # Collection exists with correct dim
        except Exception as e:
            logging.info(f"Qdrant collection {name} doesn't exist yet: {e}. Creating...")
        
        logging.info(f"Creating Qdrant collection {name} with dim={self.dim}")
        self.client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=self.dim, distance=Distance.COSINE),
        )
        
        # Create payload indexes for filtering
        self._ensure_payload_indexes(name)
        logging.info(f"Qdrant collection {name} created successfully")
    
    def _ensure_payload_indexes(self, collection_name: str) -> None:
        """Ensure payload indexes exist for filtering."""
        import logging
        try:
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="scope",
                field_schema="keyword"
            )
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="owner_id", 
                field_schema="keyword"
            )
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="document_id",
                field_schema="keyword"
            )
            logging.info(f"Created payload indexes for collection {collection_name}")
        except Exception as e:
            logging.warning(f"Failed to create payload indexes for {collection_name}: {e}")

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
        """Upsert document description embedding into Qdrant.
        
        Point ID is derived from document_id hash for consistency.
        Payload stores the original document_id as string for filtering.
        """
        if not vector or len(vector) == 0:
            # Skip upsert if no vector
            return
        payload = {
            "document_id": document_id,
            "owner_id": owner_id or "",  # Qdrant doesn't handle None well in filters
            "scope": scope,
            "title": title,
        }
        point_id = _make_point_id(document_id)
        try:
            self.client.upsert(
                collection_name=self.c_descriptions,
                points=[PointStruct(id=point_id, vector=list(vector), payload=payload)],
            )
        except Exception as e:
            import logging
            logging.error(
                f"Qdrant upsert_description failed | "
                f"doc_id={document_id} point_id={point_id} point_type={type(point_id).__name__} "
                f"vec_len={len(vector)} payload={payload} | error={e}"
            )
            raise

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
        """Upsert chunk embedding into Qdrant.
        
        Point ID is provided as string (e.g., "doc_uuid_0") and hashed to int.
        Payload stores document_id, owner_id, scope, ordinal, section for filtering.
        """
        if not vector or len(vector) == 0:
            # Skip upsert if no vector
            return
        payload = {
            "document_id": document_id,
            "owner_id": owner_id or "",  # Qdrant doesn't handle None well in filters
            "scope": scope,
            "ordinal": ordinal,
            "section": section,
        }
        pid = _make_point_id(point_id)
        self.client.upsert(
            collection_name=self.c_chunks,
            points=[PointStruct(id=pid, vector=list(vector), payload=payload)],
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
        """Search document descriptions by vector similarity.
        
        Filters:
        - scopes: Match any of the provided scopes (personal, global)
        - owner_id: When provided, includes personal docs for this user + global docs
        
        Returns documents sorted by similarity score descending.
        """
        # Build filter conditions
        must: List[Any] = []
        should: List[Any] = []
        
        # Scope filter
        if scopes:
            if len(scopes) == 1:
                must.append(FieldCondition(key="scope", match=MatchValue(value=scopes[0])))
            else:
                # Multiple scopes: use should (OR)
                should.extend([FieldCondition(key="scope", match=MatchValue(value=s)) for s in scopes])
        
        # Owner filter: match owner_id OR empty string (global docs)
        if owner_id:
            # When querying personal+global: owner_id matches user OR ""
            should.append(FieldCondition(key="owner_id", match=MatchValue(value=owner_id)))
            should.append(FieldCondition(key="owner_id", match=MatchValue(value="")))
        
        # Construct filter
        # Note: Qdrant's Filter doesn't support min_should_match in all versions
        # When using 'should', at least one must match by default
        if should and must:
            flt = Filter(must=must, should=should)
        elif should:
            flt = Filter(should=should)
        elif must:
            flt = Filter(must=must)
        else:
            flt = None
        
        import logging
        logging.info(f"search_descriptions | collection={self.c_descriptions}, limit={limit}, filter={flt}")
        
        try:
            res = self.client.search(
                collection_name=self.c_descriptions,
                query_vector=list(vector),
                limit=limit,
                query_filter=flt,
            )
            logging.info(f"search_descriptions | returned {len(res)} results")
        except Exception as e:
            # Collection may not exist yet or Qdrant not ready; treat as no results
            logging.warning(f"search_descriptions failed: {e}. Returning empty results. Collection: {self.c_descriptions}")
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


