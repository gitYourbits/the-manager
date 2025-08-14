from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional, Tuple

from celery import shared_task
from django.db import transaction
from django.conf import settings

from common.openai_utils import OpenAIClient
from ingestion.parsers import parse_any
from ingestion.chunker import chunk_text
from ingestion.nlp import extract_entities
from retrieval.qdrant_wrapper import ensure_collection, upsert_points
from kb_global.models import GlobalKnowledgeDocument, GlobalKnowledgeChunk
from kb_personal.models import PersonalKnowledgeDocument, PersonalKnowledgeChunk


def _embed_and_upsert(
    chunks: List[Dict[str, Any]],
    payload_base: Dict[str, Any],
    collection: str,
) -> Dict[int, str]:
    client = OpenAIClient()
    # Filter empty/whitespace chunks to avoid zero-length embeddings
    filtered = [c for c in chunks if c.get("text", "").strip()]
    if not filtered:
        return {}
    vectors = client.embed([c["text"] for c in filtered])
    ensure_collection(collection, vector_size=len(vectors[0]) if vectors else 1536)
    ids = [str(uuid.uuid4()) for _ in filtered]
    payloads = []
    for cid, c in zip(ids, filtered):
        payload = {
            **payload_base,
            **(c.get("metadata") or {}),
            "chunk_index": c["index"],
            "start": c["start_offset"],
            "end": c["end_offset"],
            "chunk": c["text"],
        }
        payloads.append(payload)
    upsert_points(collection=collection, vectors=vectors, payloads=payloads, ids=ids)
    # Return mapping from chunk_index -> vector_id
    return {c["index"]: cid for cid, c in zip(ids, filtered)}


@shared_task(bind=True)
def ingest_global(self, file_bytes: bytes = b"", text: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None, content_type: Optional[str] = None, filename: Optional[str] = None) -> str:
    metadata = metadata or {}
    if not text:
        parsed, _ = parse_any(file_bytes, content_type or "", filename)
    else:
        parsed = text

    with transaction.atomic():
        doc = GlobalKnowledgeDocument.objects.create(
            title=metadata.get("title", filename or "Untitled"),
            content=parsed,
            source=metadata.get("source", "upload"),
            tags=metadata.get("tags", []),
            metadata={k: v for k, v in metadata.items() if k not in {"title", "source", "tags"}},
        )

        ents = extract_entities(parsed)
        doc.metadata = {**doc.metadata, "entities": ents}
        doc.save(update_fields=["metadata"])

        chunks = chunk_text(parsed)
        # Skip if no meaningful chunks
        if not any(c.get("text", "").strip() for c in chunks):
            return str(doc.id)
        chunk_records: List[GlobalKnowledgeChunk] = []
        for c in chunks:
            chunk_records.append(
                GlobalKnowledgeChunk(
                    document=doc,
                    chunk_index=c["index"],
                    text=c["text"],
                    start_offset=c["start_offset"],
                    end_offset=c["end_offset"],
                    metadata={"entities": []},
                )
            )
        GlobalKnowledgeChunk.objects.bulk_create(chunk_records, batch_size=500)

    payload_base = {
        "doc_id": str(doc.id),
        "scope": "global",
        "tags": doc.tags,
        "source": doc.source,
    }
    index_to_vid = _embed_and_upsert(chunks, payload_base, collection=getattr(settings, "QDRANT_GLOBAL_COLLECTION", "global_kb"))

    # persist vector ids aligned by chunk_index
    if index_to_vid:
        for ch in doc.chunks.all():
            vid = index_to_vid.get(ch.chunk_index)
            if vid:
                ch.vector_id = vid
                ch.save(update_fields=["vector_id"])

    return str(doc.id)


@shared_task(bind=True)
def ingest_personal(self, artist_id: str, file_bytes: bytes = b"", text: Optional[str] = None, metadata: Optional[Dict[str, Any]] = None, content_type: Optional[str] = None, filename: Optional[str] = None) -> str:
    metadata = metadata or {}
    if not text:
        parsed, _ = parse_any(file_bytes, content_type or "", filename)
    else:
        parsed = text

    with transaction.atomic():
        doc = PersonalKnowledgeDocument.objects.create(
            artist_id=artist_id,
            title=metadata.get("title", filename or "Untitled"),
            content=parsed,
            source=metadata.get("source", "upload"),
            tags=metadata.get("tags", []),
            confidentiality=metadata.get("confidentiality", "private"),
            metadata={k: v for k, v in metadata.items() if k not in {"title", "source", "tags", "confidentiality"}},
        )

        ents = extract_entities(parsed)
        doc.metadata = {**doc.metadata, "entities": ents}
        doc.save(update_fields=["metadata"])

        chunks = chunk_text(parsed)
        if not any(c.get("text", "").strip() for c in chunks):
            return str(doc.id)
        chunk_records: List[PersonalKnowledgeChunk] = []
        for c in chunks:
            chunk_records.append(
                PersonalKnowledgeChunk(
                    document=doc,
                    chunk_index=c["index"],
                    text=c["text"],
                    start_offset=c["start_offset"],
                    end_offset=c["end_offset"],
                    metadata={"entities": []},
                )
            )
        PersonalKnowledgeChunk.objects.bulk_create(chunk_records, batch_size=500)

    payload_base = {
        "doc_id": str(doc.id),
        "artist_id": artist_id,
        "scope": "personal",
        "tags": doc.tags,
        "source": doc.source,
        "confidentiality": doc.confidentiality,
    }
    index_to_vid = _embed_and_upsert(chunks, payload_base, collection=getattr(settings, "QDRANT_PERSONAL_COLLECTION", "personal_kb"))

    if index_to_vid:
        for ch in doc.chunks.all():
            vid = index_to_vid.get(ch.chunk_index)
            if vid:
                ch.vector_id = vid
                ch.save(update_fields=["vector_id"])

    return str(doc.id)


