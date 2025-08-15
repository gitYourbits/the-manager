from django.http import JsonResponse, HttpRequest
from ingestion.tasks import ingest_global, ingest_personal, delete_document_remote
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from django.shortcuts import get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Q
import json

from docs.models import Document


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
	file_bytes = f.read() if f else (request.data.get("text", "").encode("utf-8"))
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
	delete_document_remote.delay(str(d.id))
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
	mode = request.data.get("mode", "blended")
	agentic = bool(request.data.get("agentic", False))
	p = getattr(getattr(user, "persona", None), "data", {}) if is_auth else {}
	from orchestrator.engine import orchestrate_answer
	result = orchestrate_answer(artist_id, artist_name, q, p, mode=mode, agentic=agentic)
	return JsonResponse(result)

