from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple
import logging

from django.conf import settings

from common.openai_utils import OpenAIClient
from retrieval.qdrant_client import KBIndex
from docs.models import Document, DocChunk


logger = logging.getLogger(__name__)


def _count_tokens(text: str, model: Optional[str] = None) -> int:
    try:
        import tiktoken  # type: ignore
        enc = tiktoken.encoding_for_model(model or getattr(settings, "GEN_MODEL", "gpt-4o"))
        return len(enc.encode(text or ""))
    except Exception:
        return max(1, len((text or "").split()))


def _embed_query(text: str) -> List[float]:
    try:
        vecs = OpenAIClient().embed(text or "")
        return vecs[0] if vecs else []
    except Exception:
        logger.exception("retrieval.embed_query failed; returning empty vector")
        return []


def target_documents(artist_id: Optional[str], query_text: str, top_n: int = 5, min_score: Optional[float] = None) -> List[Dict[str, Any]]:
    """Return top document candidates via description similarity (personal + global when artist_id present)."""
    import logging
    logging.info(f"target_documents | artist_id={artist_id}, query='{query_text[:50]}...', top_n={top_n}")
    
    kb = KBIndex()
    # Ensure collections exist (idempotent, checks before creating)
    try:
        kb.ensure_collections()
    except Exception as e:
        logging.warning(f"target_documents | ensure_collections failed: {e}")
    
    qvec = _embed_query(query_text)
    if not qvec:
        logging.warning("target_documents | embedding failed, returning empty results")
        return []
    
    scopes: List[str] = [Document.SCOPE_GLOBAL]
    owner: Optional[str] = None
    if artist_id:
        scopes = [Document.SCOPE_PERSONAL, Document.SCOPE_GLOBAL]
        owner = artist_id
    
    logging.info(f"target_documents | searching with scopes={scopes}, owner={owner}, vector_dim={len(qvec)}")
    results = kb.search_descriptions(owner_id=owner, scopes=scopes, vector=qvec, limit=top_n)
    logging.info(f"target_documents | found {len(results)} documents: {[r.get('title', 'unknown') for r in results]}")
    
    # Return all results without threshold filtering - let LLM rerank based on relevance
    return results


def select_chunks_for_docs(query_text: str, document_ids: Sequence[str], top_k: int = 20, min_score: Optional[float] = None) -> List[Dict[str, Any]]:
    """Vector search over chunks within targeted documents.

    Returns chunk metadata with scores and attaches local DB info for section/ordinal.
    """
    import logging
    logging.info(f"select_chunks_for_docs | query='{query_text[:50]}...', doc_ids={document_ids[:3]}, top_k={top_k}")
    
    if not document_ids:
        logging.warning("select_chunks_for_docs | no document_ids provided")
        return []
    
    kb = KBIndex()
    qvec = _embed_query(query_text)
    if not qvec:
        logging.warning("select_chunks_for_docs | embedding failed")
        return []
    
    logging.info(f"select_chunks_for_docs | calling search_chunks with {len(document_ids)} doc_ids, limit={top_k}")
    res = kb.search_chunks(document_ids=list(document_ids), vector=qvec, limit=top_k)
    logging.info(f"select_chunks_for_docs | found {len(res)} chunks from Qdrant")
    
    # enrich from DB
    by_doc: Dict[str, Dict[int, DocChunk]] = {}
    chunks = DocChunk.objects.filter(document_id__in=document_ids)
    logging.info(f"select_chunks_for_docs | found {chunks.count()} chunks in DB")
    
    for ch in chunks:
        by_doc.setdefault(str(ch.document_id), {})[int(ch.ordinal)] = ch
    
    out: List[Dict[str, Any]] = []
    for r in res:
        d = str(r.get("document_id"))
        o = int(r.get("ordinal", 0))
        ch = by_doc.get(d, {}).get(o)
        if not ch:
            logging.warning(f"select_chunks_for_docs | chunk not found in DB: doc={d}, ordinal={o}")
            continue
        out.append({
            "document_id": d,
            "ordinal": o,
            "section": ch.section,
            "score": float(r.get("score", 0.0)),
            "chunk_text": ch.chunk_text,
            "chunk_tokens": int(ch.chunk_tokens or 0) or _count_tokens(ch.chunk_text or ""),
            "summary_text": ch.summary_text,
            "summary_tokens": int(ch.summary_tokens or 0) or _count_tokens(ch.summary_text or ""),
        })
    
    logging.info(f"select_chunks_for_docs | returning {len(out)} chunks")
    # Return all chunks without threshold filtering - let LLM rerank based on relevance
    # Results are already sorted by similarity score descending
    return out


def materialize_context(chunks: List[Dict[str, Any]], doc_titles: Dict[str, str], budget_tokens: int, needs_full_document: bool = False) -> Tuple[str, List[Dict[str, Any]]]:
    """Choose between full chunks and summaries under a token budget.

    Args:
        chunks: List of chunk metadata
        doc_titles: Document ID to title mapping
        budget_tokens: Token budget for context
        needs_full_document: If True, prioritize completeness over budget for rewrite queries

    Returns (context_text, used_chunks_metadata).
    """
    used: List[Dict[str, Any]] = []
    remaining = max(0, int(budget_tokens))
    lines: List[str] = []
    
    # For rewrite queries, use a more aggressive budget strategy
    if needs_full_document:
        # Calculate total tokens needed for all chunks
        total_tokens = sum(item.get("chunk_tokens", 0) for item in chunks)
        
        # If total fits within 1.5x budget, use all full chunks
        if total_tokens <= budget_tokens * 1.5:
            for item in chunks:
                doc_id = item["document_id"]
                title = doc_titles.get(doc_id, "")
                text = item.get("chunk_text", "")
                if text:
                    lines.append(f"[Doc: {title}] {text}")
                    meta = dict(item)
                    meta["used_summary"] = False
                    used.append(meta)
            return ("\n\n".join(lines), used)
        
        # Otherwise, use summaries but try to include all chunks
        for item in chunks:
            doc_id = item["document_id"]
            title = doc_titles.get(doc_id, "")
            
            # Try full chunk first
            need = item.get("chunk_tokens", 0)
            text = item.get("chunk_text", "")
            used_summary = False
            
            # If full chunk doesn't fit, use summary
            if need > remaining and item.get("summary_text"):
                need = item.get("summary_tokens", 0)
                text = item.get("summary_text", "")
                used_summary = True
            
            # Skip only if neither fits
            if need <= 0 or need > remaining:
                continue
                
            lines.append(f"[Doc: {title}] {text}")
            remaining -= int(need)
            meta = dict(item)
            meta["used_summary"] = used_summary
            used.append(meta)
            
            # For rewrite queries, be more lenient with budget
            if remaining <= 0 and len(used) < len(chunks) * 0.8:  # If we've used less than 80% of chunks
                remaining = budget_tokens * 0.2  # Allow 20% more budget
                
        return ("\n\n".join(lines), used)
    
    # Standard behavior for non-rewrite queries
    for item in chunks:
        doc_id = item["document_id"]
        title = doc_titles.get(doc_id, "")
        # prefer full chunk, fallback to summary when needed
        need = item.get("chunk_tokens", 0)
        text = item.get("chunk_text", "")
        used_summary = False
        if need > remaining and item.get("summary_text"):
            need = item.get("summary_tokens", 0)
            text = item.get("summary_text", "")
            used_summary = True
        if need <= 0 or need > remaining:
            continue
        lines.append(f"[Doc: {title}] {text}")
        remaining -= int(need)
        meta = dict(item)
        meta["used_summary"] = used_summary
        used.append(meta)
        if remaining <= 0:
            break
    return ("\n\n".join(lines), used)


