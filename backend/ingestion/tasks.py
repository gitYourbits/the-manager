from __future__ import annotations

import hashlib
import uuid
from typing import Any, Dict, List, Optional

from celery import shared_task
from django.db import transaction
from django.conf import settings

from docs.models import Document, VectorStoreBinding
from accounts.models import User
from common.openai_utils import OpenAIClient
from retrieval.qdrant_client import KBIndex
from docs.models import DocChunk


def _sha256(data: bytes) -> str:
    sha = hashlib.sha256()
    sha.update(data)
    return sha.hexdigest()


def _count_tokens(text: str) -> int:
    try:
        import tiktoken  # type: ignore
        enc = tiktoken.encoding_for_model(getattr(settings, "GEN_MODEL", "gpt-4o"))
        return len(enc.encode(text or ""))
    except Exception:
        return max(1, len((text or "").split()))


def _clean_text(text: str) -> str:
    """Remove NUL bytes and other problematic characters for Postgres."""
    if not text:
        return ""
    # Remove NUL bytes (0x00) - Postgres can't store them
    cleaned = text.replace('\x00', '')
    # Remove other control characters except newlines/tabs
    cleaned = ''.join(char for char in cleaned if ord(char) >= 32 or char in '\n\r\t')
    return cleaned


def _extract_text_from_file(file_bytes: bytes, content_type: Optional[str], filename: Optional[str]) -> str:
    """Extract text from various file formats."""
    import logging
    import io
    
    # Try to infer type from filename or content_type
    ext = (filename or "").lower().split('.')[-1] if filename else ""
    mime = (content_type or "").lower()
    
    # DOCX files
    if ext == "docx" or "wordprocessingml" in mime or "vnd.openxmlformats" in mime:
        try:
            from docx import Document as DocxDocument
            doc = DocxDocument(io.BytesIO(file_bytes))
            text = "\n\n".join([para.text for para in doc.paragraphs if para.text.strip()])
            logging.info(f"_extract_text_from_file | extracted {len(text)} chars from DOCX")
            return text
        except Exception as e:
            logging.error(f"_extract_text_from_file | DOCX parsing failed: {e}")
    
    # PDF files
    if ext == "pdf" or "pdf" in mime:
        try:
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(file_bytes))
            text = "\n\n".join([page.extract_text() for page in reader.pages if page.extract_text()])
            logging.info(f"_extract_text_from_file | extracted {len(text)} chars from PDF")
            return text
        except Exception as e:
            logging.error(f"_extract_text_from_file | PDF parsing failed: {e}")
    
    # Plain text files (TXT, MD, etc.)
    if ext in ("txt", "md", "markdown", "json", "csv", "log") or "text/plain" in mime or not mime:
        try:
            text = file_bytes.decode("utf-8", errors="ignore")
            logging.info(f"_extract_text_from_file | decoded {len(text)} chars as UTF-8")
            return text
        except Exception as e:
            logging.error(f"_extract_text_from_file | UTF-8 decoding failed: {e}")
    
    # Fallback: try UTF-8 decode
    logging.warning(f"_extract_text_from_file | unknown format (type={content_type}, filename={filename}), trying UTF-8")
    return file_bytes.decode("utf-8", errors="ignore")


def _chunk_text_tokens(text: str, target_tokens: int = 800, overlap_tokens: int = 100) -> list[str]:
    if not text:
        return []
    # Clean text first
    text = _clean_text(text)
    if not text:
        return []
    
    try:
        import tiktoken  # type: ignore
        enc = tiktoken.encoding_for_model(getattr(settings, "GEN_MODEL", "gpt-4o"))
        tokens = enc.encode(text)
        chunks: list[str] = []
        start = 0
        step = max(1, target_tokens - overlap_tokens)
        while start < len(tokens):
            end = min(len(tokens), start + target_tokens)
            piece = enc.decode(tokens[start:end])
            chunks.append(piece)
            if end == len(tokens):
                break
            start += step
        return chunks
    except Exception:
        # Fallback: rough word-based splitting
        words = text.split()
        approx_ratio = 3  # ~3 chars/token heuristic fallback
        approx_target_words = max(1, target_tokens * approx_ratio)
        approx_step_words = max(1, (target_tokens - overlap_tokens) * approx_ratio)
        chunks: list[str] = []
        start = 0
        while start < len(words):
            end = min(len(words), start + approx_target_words)
            piece = " ".join(words[start:end])
            chunks.append(piece)
            if end == len(words):
                break
            start += approx_step_words
        return chunks


def _summarize_chunk(client: OpenAIClient, text: str, target_tokens: int = 160) -> str:
    if not text:
        return ""
    prompt = (
        "Summarize the following content concisely with high fidelity. "
        f"Target length ≤ {target_tokens} tokens. Avoid fluff; keep key facts, numbers, and structure.\n\n"
        f"Content:\n{text}"
    )
    summary = client.generate(
        system_prompt="You create precise, compact summaries with strict length discipline.",
        user_prompt=prompt,
    )
    return summary.strip()


def _ensure_store_ids(client: OpenAIClient, owner_id: Optional[str], scope: str) -> str:
    if scope == Document.SCOPE_GLOBAL:
        # Reuse existing binding if present to avoid creating multiple global stores
        binding = VectorStoreBinding.objects.filter(scope=Document.SCOPE_GLOBAL, owner=None).first()
        if binding:
            vsid = binding.vector_store_id
            # Mirror into settings for convenience
            try:
                settings.OPENAI_VECTORSTORE_GLOBAL_ID = vsid
            except Exception:
                pass
            return vsid
        else:
            store_id = settings.OPENAI_VECTORSTORE_GLOBAL_ID
            if not store_id:
                store_id = client.ensure_vector_store(name="global_kb")
            # persist binding for durability
            VectorStoreBinding.objects.update_or_create(scope=Document.SCOPE_GLOBAL, owner=None, defaults={"vector_store_id": store_id})
            # mirror into settings for this process
            try:
                settings.OPENAI_VECTORSTORE_GLOBAL_ID = store_id
            except Exception:
                pass
            return store_id
    else:
        # Prefer existing binding if present
        binding = VectorStoreBinding.objects.filter(scope=Document.SCOPE_PERSONAL, owner_id=owner_id).first()
        if binding:
            vsid = binding.vector_store_id
        else:
            name = f"artist_{owner_id}"
            vsid = client.ensure_vector_store(name=name)
            VectorStoreBinding.objects.update_or_create(scope=Document.SCOPE_PERSONAL, owner_id=owner_id, defaults={"vector_store_id": vsid})
        # Mirror onto User for orchestrator compatibility
        try:
            User.objects.filter(id=owner_id).update(openai_vector_store_id=vsid)
        except Exception:
            pass
        return vsid


@shared_task
def ingest_global(file_bytes: bytes = b"", metadata: Optional[Dict[str, Any]] = None, content_type: Optional[str] = None, filename: Optional[str] = None, tags: Optional[List[str]] = None, document_id: Optional[str] = None) -> str:
    client = OpenAIClient()
    kb = KBIndex()
    kb.ensure_collections()
    with transaction.atomic():
        if document_id:
            doc = Document.objects.select_for_update().get(id=document_id)
        else:
            sha = _sha256(file_bytes)
            doc = Document.objects.create(
                title=filename or "document",
                owner=None,
                scope=Document.SCOPE_GLOBAL,
                mime_type=content_type or "application/octet-stream",
                size_bytes=len(file_bytes),
                sha256=sha,
                tags=tags or [],
                metadata=metadata or {},
                status=Document.STATUS_UPLOADED,
            )
        # Build doc description and chunks
        if file_bytes:
            text = _extract_text_from_file(file_bytes, content_type, filename)
            text = _clean_text(text)  # Remove NUL bytes and control chars
        else:
            # Accept optional text in metadata for non-file uploads
            text = _clean_text((metadata or {}).get("text", ""))

        # Doc description from first slice of text (or filename fallback)
        text_for_desc = text[:1200] or (metadata or {}).get("text_preview") or (filename or "document")
        desc = f"{doc.title} — {text_for_desc}"
        doc.description = desc
        try:
            vec = client.embed(desc)[0]
        except Exception:
            vec = []
        kb.upsert_description(document_id=str(doc.id), owner_id=None, scope=doc.scope, title=doc.title, vector=vec)
        # Chunking (800 target, 100 overlap) + per-chunk 160-token summaries
        chunks: List[str] = _chunk_text_tokens(text, target_tokens=800, overlap_tokens=100) if text else []
        for idx, ch in enumerate(chunks):
            summary = _summarize_chunk(client, ch, target_tokens=160)
            vec_c = client.embed(ch[:4000])[0] if ch else []
            DocChunk.objects.create(
                document=doc,
                ordinal=idx,
                section="",
                chunk_text=ch,
                chunk_tokens=_count_tokens(ch),
                summary_text=summary,
                summary_tokens=_count_tokens(summary),
                chunk_embedding=vec_c,
            )
            kb.upsert_chunk(
                point_id=f"{doc.id}_{idx}",
                document_id=str(doc.id),
                owner_id=None,
                scope=doc.scope,
                ordinal=idx,
                section="",
                vector=vec_c,
            )
        doc.status = Document.STATUS_INDEXED
        doc.save(update_fields=["description", "description_tokens", "status", "updated_at"])
    return str(doc.id)


@shared_task
def ingest_personal(artist_id: str, file_bytes: bytes = b"", metadata: Optional[Dict[str, Any]] = None, content_type: Optional[str] = None, filename: Optional[str] = None, tags: Optional[List[str]] = None, document_id: Optional[str] = None) -> str:
    client = OpenAIClient()
    kb = KBIndex()
    kb.ensure_collections()
    with transaction.atomic():
        if document_id:
            doc = Document.objects.select_for_update().get(id=document_id)
        else:
            sha = _sha256(file_bytes)
            doc = Document.objects.create(
                title=filename or "document",
                owner_id=artist_id,
                scope=Document.SCOPE_PERSONAL,
                mime_type=content_type or "application/octet-stream",
                size_bytes=len(file_bytes),
                sha256=sha,
                tags=tags or [],
                metadata=metadata or {},
                status=Document.STATUS_UPLOADED,
            )
        # Build doc description and chunks
        if file_bytes:
            text = _extract_text_from_file(file_bytes, content_type, filename)
            text = _clean_text(text)  # Remove NUL bytes and control chars
        else:
            text = _clean_text((metadata or {}).get("text", ""))
        text_for_desc = text[:1200] or (metadata or {}).get("text_preview") or (filename or "document")
        desc = f"{doc.title} — {text_for_desc}"
        doc.description = desc
        doc.description_tokens = _count_tokens(desc)
        try:
            vec = client.embed(desc)[0]
        except Exception as e:
            import logging
            logging.error(f"ingest_personal | embed_description failed for doc {doc.id}: {e}")
            vec = []
        
        if vec:
            try:
                kb.upsert_description(
                    document_id=str(doc.id),
                    owner_id=str(artist_id),
                    scope=doc.scope,
                    title=doc.title,
                    vector=vec
                )
            except Exception as e:
                import logging
                logging.error(f"ingest_personal | upsert_description failed for doc {doc.id}: {e}")
                raise  # Re-raise to see full traceback
        chunks: List[str] = _chunk_text_tokens(text, target_tokens=800, overlap_tokens=100) if text else []
        for idx, ch in enumerate(chunks):
            summary = _summarize_chunk(client, ch, target_tokens=160)
            vec_c = client.embed(ch[:4000])[0] if ch else []
            DocChunk.objects.create(
                document=doc,
                ordinal=idx,
                section="",
                chunk_text=ch,
                chunk_tokens=_count_tokens(ch),
                summary_text=summary,
                summary_tokens=_count_tokens(summary),
                chunk_embedding=vec_c,
            )
            kb.upsert_chunk(
                point_id=f"{doc.id}_{idx}",
                document_id=str(doc.id),
                owner_id=str(artist_id),
                scope=doc.scope,
                ordinal=idx,
                section="",
                vector=vec_c,
            )
        doc.status = Document.STATUS_INDEXED
        doc.save(update_fields=["description", "description_tokens", "status", "updated_at"])
    return str(doc.id)


@shared_task
def delete_document_remote(document_id: str, openai_vector_store_id: Optional[str] = None, openai_file_id: Optional[str] = None) -> None:
    # With Qdrant as the only vector DB, remote delete is a no-op for OpenAI
    try:
        doc = Document.objects.get(id=document_id)
        doc.delete()
    except Document.DoesNotExist:
        return


