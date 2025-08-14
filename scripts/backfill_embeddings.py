#!/usr/bin/env python
import os
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "manager_backend.settings")
django.setup()

from typing import Any, Dict, List
import uuid

from django.conf import settings
from django.db import transaction

from kb_global.models import GlobalKnowledgeDocument, GlobalKnowledgeChunk
from kb_personal.models import PersonalKnowledgeDocument, PersonalKnowledgeChunk
from ingestion.chunker import chunk_text
from common.openai_utils import OpenAIClient
from retrieval.qdrant_wrapper import ensure_collection, upsert_points


def _embed_and_upsert(chunks: List[Dict[str, Any]], payload_base: Dict[str, Any], collection: str) -> List[str]:
    client = OpenAIClient()
    vectors = client.embed([c["text"] for c in chunks])
    ensure_collection(collection, vector_size=len(vectors[0]) if vectors else 1536)
    ids = [str(uuid.uuid4()) for _ in chunks]
    payloads = []
    for cid, c in zip(ids, chunks):
        payload = {**payload_base, **(c.get("metadata") or {}), "chunk_index": c["index"], "start": c["start_offset"], "end": c["end_offset"]}
        payloads.append(payload)
    upsert_points(collection=collection, vectors=vectors, payloads=payloads, ids=ids)
    return ids


def backfill_global():
    qs = GlobalKnowledgeDocument.objects.all()
    for doc in qs.iterator():
        if doc.chunks.exists():
            # update missing vector_ids only
            missing = doc.chunks.filter(vector_id__isnull=True).order_by("chunk_index")
            if not missing.exists():
                continue
            chunks = [
                {
                    "index": c.chunk_index,
                    "text": c.text,
                    "start_offset": c.start_offset,
                    "end_offset": c.end_offset,
                    "metadata": {},
                }
                for c in missing
            ]
        else:
            # create chunks then embed
            chunks = chunk_text(doc.content)
            with transaction.atomic():
                GlobalKnowledgeChunk.objects.bulk_create([
                    GlobalKnowledgeChunk(
                        document=doc,
                        chunk_index=c["index"],
                        text=c["text"],
                        start_offset=c["start_offset"],
                        end_offset=c["end_offset"],
                        metadata={},
                    )
                    for c in chunks
                ])
        payload_base = {"doc_id": str(doc.id), "scope": "global", "tags": doc.tags, "source": doc.source}
        ids = _embed_and_upsert(chunks, payload_base, collection=getattr(settings, "QDRANT_GLOBAL_COLLECTION", "global_kb"))
        # Store vector ids
        for c, vid in zip(doc.chunks.order_by("chunk_index"), ids):
            c.vector_id = vid
            c.save(update_fields=["vector_id"])


def backfill_personal():
    qs = PersonalKnowledgeDocument.objects.all()
    for doc in qs.iterator():
        if doc.chunks.exists():
            missing = doc.chunks.filter(vector_id__isnull=True).order_by("chunk_index")
            if not missing.exists():
                continue
            chunks = [
                {
                    "index": c.chunk_index,
                    "text": c.text,
                    "start_offset": c.start_offset,
                    "end_offset": c.end_offset,
                    "metadata": {},
                }
                for c in missing
            ]
        else:
            chunks = chunk_text(doc.content)
            with transaction.atomic():
                PersonalKnowledgeChunk.objects.bulk_create([
                    PersonalKnowledgeChunk(
                        document=doc,
                        chunk_index=c["index"],
                        text=c["text"],
                        start_offset=c["start_offset"],
                        end_offset=c["end_offset"],
                        metadata={},
                    )
                    for c in chunks
                ])
        payload_base = {
            "doc_id": str(doc.id),
            "artist_id": str(doc.artist_id),
            "scope": "personal",
            "tags": doc.tags,
            "source": doc.source,
            "confidentiality": doc.confidentiality,
        }
        ids = _embed_and_upsert(chunks, payload_base, collection=getattr(settings, "QDRANT_PERSONAL_COLLECTION", "personal_kb"))
        for c, vid in zip(doc.chunks.order_by("chunk_index"), ids):
            c.vector_id = vid
            c.save(update_fields=["vector_id"])


if __name__ == "__main__":
    backfill_global()
    backfill_personal()
    print("Backfill complete.")

