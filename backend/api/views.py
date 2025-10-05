from django.http import JsonResponse, HttpRequest
from django.http import StreamingHttpResponse
from ingestion.tasks import ingest_global, ingest_personal, delete_document_remote
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Q
import json

from docs.models import Document
import logging
import uuid
from common.openai_utils import OpenAIClient
from conversations.models import Conversation, Message


def health(request: HttpRequest):
	return JsonResponse({"ok": True})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def docs_upload(request):
	"""Upload a global or personal document. scope in body: 'global'|'personal'."""
	scope = request.data.get("scope", "personal").lower()
	if scope not in {Document.SCOPE_GLOBAL, Document.SCOPE_PERSONAL}:
		scope = Document.SCOPE_PERSONAL
	if scope == Document.SCOPE_GLOBAL and not request.user.is_staff:
		return JsonResponse({"error": "admin_only"}, status=403)
	meta_raw = request.data.get("metadata")
	if isinstance(meta_raw, (bytes, str)):
		try:
			meta = json.loads(meta_raw)
		except Exception:
			meta = {}
	else:
		meta = meta_raw or {}
	tags_raw = request.data.get("tags")
	if isinstance(tags_raw, (bytes, str)):
		try:
			tags = json.loads(tags_raw)
		except Exception:
			tags = []
	else:
		tags = tags_raw or []
	f = request.FILES.get("file")
	text_fallback = request.data.get("text", "")
	if not f and not text_fallback:
		return JsonResponse({"error": "no_content", "detail": "Provide a file or non-empty text."}, status=400)
	file_bytes = f.read() if f else text_fallback.encode("utf-8")
	filename = getattr(f, 'name', 'text.txt')
	content_type = getattr(f, 'content_type', 'text/plain')
	owner = None if scope == Document.SCOPE_GLOBAL else request.user
	# Defer ingestion to Celery; the task will upload to OpenAI Files/Vector Store and set IDs
	if scope == Document.SCOPE_GLOBAL:
		job = ingest_global.delay(file_bytes=file_bytes, metadata=meta, content_type=content_type, filename=filename, tags=tags)
	else:
		job = ingest_personal.delay(artist_id=str(request.user.id), file_bytes=file_bytes, metadata=meta, content_type=content_type, filename=filename, tags=tags)
	return JsonResponse({"job_id": job.id})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def docs_list(request):
	"""List documents with optional filters: scope, status, tag."""
	scope = request.GET.get("scope")
	status = request.GET.get("status")
	tag = request.GET.get("tag")
	qs = Document.objects.all()
	if scope == Document.SCOPE_GLOBAL:
		qs = qs.filter(scope=Document.SCOPE_GLOBAL)
	else:
		qs = qs.filter(Q(scope=Document.SCOPE_PERSONAL, owner=request.user) | Q(scope=Document.SCOPE_GLOBAL))
	if status:
		qs = qs.filter(status=status)
	if tag:
		qs = qs.filter(tags__contains=[tag])
	qs = qs.order_by("-created_at")
	page = int(request.GET.get("page", "1"))
	paginator = Paginator(qs, 20)
	page_obj = paginator.get_page(page)
	items = [
		{
			"id": str(d.id),
			"title": d.title,
			"scope": d.scope,
			"status": d.status,
			"openai_file_id": d.openai_file_id,
			"openai_vector_store_id": d.openai_vector_store_id,
			"tags": d.tags,
			"created_at": d.created_at.isoformat(),
		}
		for d in page_obj
	]
	return JsonResponse({"results": items, "count": paginator.count, "num_pages": paginator.num_pages, "page": page_obj.number})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def docs_reindex(request, doc_id):
	d = get_object_or_404(Document, id=doc_id)
	if d.scope == Document.SCOPE_PERSONAL and d.owner_id != request.user.id:
		return JsonResponse({"error": "forbidden"}, status=403)
	if d.scope == Document.SCOPE_GLOBAL and not request.user.is_staff:
		return JsonResponse({"error": "admin_only"}, status=403)
	# Re-run ingestion pipeline on the stored metadata if needed
	job = None
	if d.scope == Document.SCOPE_GLOBAL:
		job = ingest_global.delay(file_bytes=b"", metadata=d.metadata, content_type=d.mime_type, filename=d.title, tags=d.tags, document_id=str(d.id))
	else:
		job = ingest_personal.delay(artist_id=str(d.owner_id), file_bytes=b"", metadata=d.metadata, content_type=d.mime_type, filename=d.title, tags=d.tags, document_id=str(d.id))
	return JsonResponse({"job_id": job.id})


@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def docs_delete(request, doc_id):
	d = get_object_or_404(Document, id=doc_id)
	if d.scope == Document.SCOPE_PERSONAL and d.owner_id != request.user.id:
		return JsonResponse({"error": "forbidden"}, status=403)
	if d.scope == Document.SCOPE_GLOBAL and not request.user.is_staff:
		return JsonResponse({"error": "admin_only"}, status=403)
	# enqueue remote delete then delete DB record
	store_id = d.openai_vector_store_id
	file_id = d.openai_file_id
	delete_document_remote.delay(str(d.id), openai_vector_store_id=store_id, openai_file_id=file_id)
	d.delete()
	return JsonResponse({"ok": True})


@api_view(["POST"]) 
@permission_classes([AllowAny])
@parser_classes([JSONParser])
def run_query(request):
	user = getattr(request, 'user', None)
	is_auth = bool(user and user.is_authenticated)
	artist_id = str(user.id) if is_auth else ""
	artist_name = (user.username or user.email) if is_auth else "Artist"
	q = request.data.get("query", "")
	if not isinstance(q, str) or not q.strip():
		return JsonResponse({"error": "invalid_query", "detail": "'query' must be a non-empty string."}, status=400)
	agentic = bool(request.data.get("agentic", False))
	p = getattr(getattr(user, "persona", None), "data", {}) if is_auth else {}
	from orchestrator.engine import orchestrate_answer
	try:
		result = orchestrate_answer(artist_id, artist_name, q, p, agentic=agentic, conversation_id=request.data.get("conversation_id"))
	except Exception as e:
		# Never surface a Django 500 HTML; return JSON with an error id
		err_id = str(uuid.uuid4())
		logging.exception("run_query failed | err_id=%s", err_id)
		return JsonResponse({"error": "internal_error", "error_id": err_id}, status=500)
	# Persist to conversation if provided
	conv_id = request.data.get("conversation_id")
	if is_auth and conv_id:
		try:
			conv = Conversation.objects.get(id=conv_id, owner_id=user.id)
			Message.objects.create(conversation=conv, role='user', content=q)
			Message.objects.create(conversation=conv, role='assistant', content=result.get('answer', ''))
			# Persist a better title once the first exchange completes. If current title is default-ish, replace it.
			current_title = (conv.title or "").strip()
			if not current_title or current_title.lower() in {"new chat", "chat", "untitled"}:
				conv.title = (q or "").strip()[:30] + ("..." if len((q or "").strip()) > 30 else "")
				conv.save(update_fields=["title"])
		except Conversation.DoesNotExist:
			pass
	return JsonResponse(result)


@api_view(["POST"]) 
@permission_classes([AllowAny])
@parser_classes([JSONParser])
def run_query_stream(request):
	"""SSE-like streaming endpoint for token-by-token responses.

	Returns text/event-stream with incremental chunks as `data: <text>\n\n`.
	Falls back to one-shot JSON on error for robustness.
	"""
	user = getattr(request, 'user', None)
	is_auth = bool(user and user.is_authenticated)
	artist_id = str(user.id) if is_auth else ""
	artist_name = (user.username or user.email) if is_auth else "Artist"
	q = request.data.get("query", "")
	agentic = bool(request.data.get("agentic", False))
	conv_id_param = request.data.get("conversation_id")
	p = getattr(getattr(user, "persona", None), "data", {}) if is_auth else {}

	try:
		from orchestrator.engine import orchestrate_answer_stream
		def event_stream():
			buffer = []
			try:
				# Initial status hint
				yield "event: status\n"
				yield "data: Understanding your request…\n\n"
				for chunk in orchestrate_answer_stream(artist_id, artist_name, q, p, conversation_id=conv_id_param):
					text = str(chunk)
					# Interpret status sentinels
					if text.startswith("__STATUS__:"):
						status_msg = text.split(":", 1)[1]
						yield "event: status\n"
						yield f"data: {status_msg}\n\n"
						continue
					buffer.append(text)
					# emit both data and a keep-alive comment to encourage flush across proxies
					yield f": keep-alive\n\n"
					yield f"data: {text}\n\n"
				# Persist conversation messages at the end if conversation_id provided
				conv_id_local = conv_id_param
				if is_auth and conv_id_local:
					try:
						conv = Conversation.objects.get(id=conv_id_local, owner_id=user.id)
						Message.objects.create(conversation=conv, role='user', content=q)
						Message.objects.create(conversation=conv, role='assistant', content="".join(buffer))
						# Name only if still default-ish (e.g., "New Chat"), avoid renaming custom titles
						if not (conv.title and conv.title.strip()) or conv.title.strip().lower() in {"new chat", "chat", "untitled"}:
							conv.title = (q or "").strip()[:30] + ("..." if len((q or "").strip()) > 30 else "")
							conv.save(update_fields=["title"])
					except Conversation.DoesNotExist:
						pass
				yield "event: done\n\n"
			except Exception as e:
				yield f"event: error\ndata: {str(e)}\n\n"
		resp = StreamingHttpResponse(event_stream(), content_type='text/event-stream; charset=utf-8')
		resp['Cache-Control'] = 'no-cache, no-transform'
		resp['X-Accel-Buffering'] = 'no'
		resp['Connection'] = 'keep-alive'
		return resp
		except Exception:
			# fallback to non-streaming
			from orchestrator.engine import orchestrate_answer
			try:
				result = orchestrate_answer(artist_id, artist_name, q, p, agentic=agentic)
			except Exception:
				err_id = str(uuid.uuid4())
				logging.exception("run_query_stream fallback failed | err_id=%s", err_id)
				return JsonResponse({"error": "internal_error", "error_id": err_id}, status=500)
			return JsonResponse(result)


@api_view(["GET"]) 
@permission_classes([IsAuthenticated])
def diag_list_store_files(request: HttpRequest):
	"""Diagnostics: List files for a given vector store ID. 
	- Admins: can inspect any store via ?store_id=...
	- Users: if no store_id provided, defaults to their personal store. If provided, must match their personal or global store.
	"""
	client = OpenAIClient()
	store_id = request.GET.get("store_id", "").strip()
	user_store_id = getattr(request.user, "openai_vector_store_id", "")
	allowed_ids = set()
	# Add personal
	if user_store_id:
		allowed_ids.add(user_store_id)
	# Add global if exists
	from docs.models import VectorStoreBinding
	global_binding = VectorStoreBinding.objects.filter(scope=Document.SCOPE_GLOBAL, owner=None).first()
	if global_binding:
		allowed_ids.add(global_binding.vector_store_id)
	# Resolve target id
	if request.user.is_staff and store_id:
		target = store_id
	elif store_id:
		if store_id not in allowed_ids:
			return JsonResponse({"error": "forbidden"}, status=403)
		target = store_id
	else:
		target = user_store_id or (global_binding.vector_store_id if global_binding else "")
	if not target:
		return JsonResponse({"files": [], "vector_store_id": target})
	files = client.list_vector_store_files(target, limit=100)
	# Filter out entries whose underlying file no longer exists (404 from files.retrieve)
	filtered = [f for f in files if client.file_exists(f.get("id"))]
	return JsonResponse({"vector_store_id": target, "files": filtered})

