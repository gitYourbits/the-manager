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


def _sha256(data: bytes) -> str:
	sha = hashlib.sha256()
	sha.update(data)
	return sha.hexdigest()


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
		store_id = _ensure_store_ids(client, None, Document.SCOPE_GLOBAL)
		if file_bytes:
			file_id = client.upload_file(filename or f"doc_{doc.id}.bin", file_bytes)
			client.attach_files_to_store(store_id, [file_id])
			doc.openai_file_id = file_id
		elif doc.openai_file_id:
			# Reindex path: ensure the stored file is attached to the current store
			client.attach_files_to_store(store_id, [doc.openai_file_id])
		doc.openai_vector_store_id = store_id
		doc.status = Document.STATUS_INDEXED
		doc.save(update_fields=["openai_file_id", "openai_vector_store_id", "status", "updated_at"])
	return str(doc.id)


@shared_task
def ingest_personal(artist_id: str, file_bytes: bytes = b"", metadata: Optional[Dict[str, Any]] = None, content_type: Optional[str] = None, filename: Optional[str] = None, tags: Optional[List[str]] = None, document_id: Optional[str] = None) -> str:
	client = OpenAIClient()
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
		store_id = _ensure_store_ids(client, artist_id, Document.SCOPE_PERSONAL)
		if file_bytes:
			file_id = client.upload_file(filename or f"doc_{doc.id}.bin", file_bytes)
			client.attach_files_to_store(store_id, [file_id])
			doc.openai_file_id = file_id
		elif doc.openai_file_id:
			# Reindex path: ensure the stored file is attached to the current personal store
			client.attach_files_to_store(store_id, [doc.openai_file_id])
		doc.openai_vector_store_id = store_id
		doc.status = Document.STATUS_INDEXED
		doc.save(update_fields=["openai_file_id", "openai_vector_store_id", "status", "updated_at"])
	return str(doc.id)


@shared_task
def delete_document_remote(document_id: str, openai_vector_store_id: Optional[str] = None, openai_file_id: Optional[str] = None) -> None:
	client = OpenAIClient()
	store_id = openai_vector_store_id
	file_id = openai_file_id
	# Fallback to DB lookup if IDs not provided
	if not store_id or not file_id:
		try:
			doc = Document.objects.get(id=document_id)
			store_id = store_id or getattr(doc, "openai_vector_store_id", "")
			file_id = file_id or getattr(doc, "openai_file_id", "")
		except Document.DoesNotExist:
			# Nothing else we can do without IDs
			return
	if store_id and file_id:
		client.detach_file_from_store(store_id, file_id)
		client.delete_file(file_id)


