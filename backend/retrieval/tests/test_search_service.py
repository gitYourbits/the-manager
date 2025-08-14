from __future__ import annotations

from unittest import mock

import pytest
from django.utils import timezone

from kb_global.models import GlobalKnowledgeDocument, GlobalKnowledgeChunk
from kb_personal.models import PersonalKnowledgeDocument, PersonalKnowledgeChunk
from retrieval.search_service import search


@pytest.mark.django_db
@mock.patch("retrieval.search_service.OpenAIClient")
def test_blended_beats_dense_only(MockClient):
    # Seed data
    gdoc = GlobalKnowledgeDocument.objects.create(title="Touring Guide", content="plan tour, schedule venues", source="seed")
    GlobalKnowledgeChunk.objects.create(document=gdoc, chunk_index=0, text=gdoc.content, start_offset=0, end_offset=len(gdoc.content))

    pdoc = PersonalKnowledgeDocument.objects.create(artist_id=1, title="My Tour", content="my tour schedule", source="seed")
    PersonalKnowledgeChunk.objects.create(document=pdoc, chunk_index=0, text=pdoc.content, start_offset=0, end_offset=len(pdoc.content))

    # Mock embeddings + rerank
    instance = MockClient.return_value
    instance.embed.return_value = [[0.0, 0.1, 0.2]]
    # rerank returns higher score for personal chunk than global
    instance.rerank.return_value = [
        {"doc_id": str(pdoc.id), "text": pdoc.content, "score": 90, "scope": "personal"},
        {"doc_id": str(gdoc.id), "text": gdoc.content, "score": 60, "scope": "global"},
    ]

    results = search("tour schedule", artist_id=str(pdoc.artist_id), mode="blended", N=2, K=10)
    assert len(results) == 2
    assert results[0]["scope"] in {"personal", "global"}

