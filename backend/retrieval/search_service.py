from __future__ import annotations

from typing import Any, Dict, List, Tuple

from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce

from kb_global.models import GlobalKnowledgeDocument, GlobalKnowledgeChunk
from kb_personal.models import PersonalKnowledgeDocument, PersonalKnowledgeChunk
from common.openai_utils import OpenAIClient
from orchestrator.rewrite import rewrite_query
from retrieval.qdrant_wrapper import search as qsearch
from common.models import KnowledgeRelation


def _fts_global(canonical_query: str, k: int) -> List[Dict[str, Any]]:
    vector = SearchVector("content")
    query = SearchQuery(canonical_query)
    qs = (
        GlobalKnowledgeDocument.objects
        .annotate(rank=SearchRank(vector, query))
        .filter(rank__gte=0.1)
        .order_by("-rank")[:k]
    )
    out = []
    for d in qs:
        out.append({"doc_id": str(d.id), "scope": "global", "rank": getattr(d, "rank", 0.0), "source": d.source})
    return out


def _fts_personal(canonical_query: str, artist_id: str, k: int) -> List[Dict[str, Any]]:
    vector = SearchVector("content")
    query = SearchQuery(canonical_query)
    qs = (
        PersonalKnowledgeDocument.objects
        .filter(artist_id=artist_id)
        .annotate(rank=SearchRank(vector, query))
        .filter(rank__gte=0.1)
        .order_by("-rank")[:k]
    )
    out = []
    for d in qs:
        out.append({"doc_id": str(d.id), "scope": "personal", "rank": getattr(d, "rank", 0.0), "source": d.source})
    return out


def _dense_global(query_vec: List[float], k: int) -> List[Dict[str, Any]]:
    return qsearch(collection="global_kb", query_vector=query_vec, top_k=k, filters={"scope": "global"})


def _dense_personal(query_vec: List[float], artist_id: str, k: int) -> List[Dict[str, Any]]:
    return qsearch(collection="personal_kb", query_vector=query_vec, top_k=k, filters={"artist_id": artist_id})


def _expand_by_graph(doc_ids: List[str]) -> List[str]:
    if not doc_ids:
        return []
    # Here we use KnowledgeRelation to find related nodes; this is a placeholder linking via metadata doc_id if stored.
    # For now, just return original set.
    return list(set(doc_ids))


def retrieve_relevant_chunks(query: str, artist_id: str | None, mode: str = "blended", N: int = 8, K: int = 50) -> List[Dict[str, Any]]:
    client = OpenAIClient()
    canonical = rewrite_query(query)

    # embeddings for dense (graceful if embedding fails)
    try:
        qvec = client.embed(canonical)[0]
    except Exception:
        qvec = []

    # sparse (FTS)
    sparse_candidates: List[Dict[str, Any]] = []
    if mode in ("blended", "global"):
        sparse_candidates.extend(_fts_global(canonical, k=min(K, 25)))
    if artist_id and mode in ("blended", "personal"):
        sparse_candidates.extend(_fts_personal(canonical, artist_id=artist_id, k=min(K, 25)))

    # dense (Qdrant)
    dense_candidates: List[Dict[str, Any]] = []
    if mode in ("blended", "global"):
        dense_candidates.extend(_dense_global(qvec, k=min(K, 25)))
    if artist_id and mode in ("blended", "personal"):
        try:
            dense_candidates.extend(_dense_personal(qvec, artist_id=artist_id, k=min(K, 25)))
        except Exception:
            pass

    # merge into candidate chunks
    candidates: List[Dict[str, Any]] = []
    # From dense, we can directly use payloads
    for r in dense_candidates:
        payload = r.get("payload", {})
        candidates.append({
            "id": r.get("id"),
            "doc_id": payload.get("doc_id"),
            "text": payload.get("chunk", ""),
            "scope": payload.get("scope", "global"),
            "score": r.get("score", 0.0),
            "why": "dense",
            "offsets": {"start": payload.get("start"), "end": payload.get("end")},
            "source": payload.get("source"),
        })

    # Expand by graph (placeholder)
    doc_ids = [c.get("doc_id") for c in candidates if c.get("doc_id")]
    doc_ids = _expand_by_graph(doc_ids)

    # From sparse, fetch top chunk for each doc (first chunk for simplicity)
    # In production, we would pull best matching chunk via extra scoring; here we pick first chunk.
    if sparse_candidates:
        gmap = {sc["doc_id"]: sc for sc in sparse_candidates}
        # Global
        g_docs = [d for d in sparse_candidates if d.get("scope") == "global"]
        for gd in g_docs:
            try:
                ch = GlobalKnowledgeChunk.objects.filter(document_id=gd["doc_id"]).order_by("chunk_index").first()
                if ch:
                    candidates.append({
                        "id": str(ch.id),
                        "doc_id": gd["doc_id"],
                        "text": ch.text,
                        "scope": "global",
                        "score": gd.get("rank", 0.0),
                        "why": "sparse",
                        "offsets": {"start": ch.start_offset, "end": ch.end_offset},
                        "source": ch.document.source,
                    })
            except Exception:
                pass
        # Personal
        p_docs = [d for d in sparse_candidates if d.get("scope") == "personal"]
        for pd in p_docs:
            try:
                ch = PersonalKnowledgeChunk.objects.filter(document_id=pd["doc_id"]).order_by("chunk_index").first()
                if ch:
                    candidates.append({
                        "id": str(ch.id),
                        "doc_id": pd["doc_id"],
                        "text": ch.text,
                        "scope": "personal",
                        "score": pd.get("rank", 0.0),
                        "why": "sparse",
                        "offsets": {"start": ch.start_offset, "end": ch.end_offset},
                        "source": ch.document.source,
                    })
            except Exception:
                pass

    # dedupe by doc_id then keep top K by score
    seen = set()
    deduped: List[Dict[str, Any]] = []
    for c in sorted(candidates, key=lambda x: x.get("score", 0), reverse=True):
        did = c.get("doc_id")
        if did and did not in seen:
            deduped.append(c)
            seen.add(did)
        if len(deduped) >= K:
            break

    # rerank with LLM to pick top N
    llm = OpenAIClient()
    reranked = llm.rerank(canonical, deduped)
    topn = reranked[:N]
    return topn


def search(query: str, artist_id: str | None, mode: str = "blended", N: int = 8, K: int = 50) -> List[Dict[str, Any]]:
    mode = (mode or "blended").lower()
    if mode not in {"blended", "personal", "global"}:
        mode = "blended"
    return retrieve_relevant_chunks(query, artist_id, mode=mode, N=N, K=K)


