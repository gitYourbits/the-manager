from django.http import JsonResponse, HttpRequest
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from ingestion.tasks import ingest_global, ingest_personal
from rest_framework.decorators import api_view, permission_classes, parser_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
import json


def health(request: HttpRequest):
    return JsonResponse({"ok": True})


@api_view(["POST"])
@permission_classes([AllowAny])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def upload_global(request):
    meta_raw = request.data.get("metadata")
    if isinstance(meta_raw, (bytes, str)):
        try:
            meta = json.loads(meta_raw)
        except Exception:
            meta = {}
    else:
        meta = meta_raw or {}
    f = request.FILES.get("file")
    file_bytes = f.read() if f else b""
    job = ingest_global.delay(file_bytes=file_bytes, metadata=meta, content_type=getattr(f, 'content_type', None), filename=getattr(f, 'name', None))
    return JsonResponse({"job_id": job.id})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def upload_personal(request):
    meta_raw = request.data.get("metadata")
    if isinstance(meta_raw, (bytes, str)):
        try:
            meta = json.loads(meta_raw)
        except Exception:
            meta = {}
    else:
        meta = meta_raw or {}
    artist_id = str(request.user.id)
    f = request.FILES.get("file")
    file_bytes = f.read() if f else b""
    job = ingest_personal.delay(artist_id=artist_id, file_bytes=file_bytes, metadata=meta, content_type=getattr(f, 'content_type', None), filename=getattr(f, 'name', None))
    return JsonResponse({"job_id": job.id})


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
    p = getattr(getattr(user, "persona", None), "data", {}) if is_auth else {}
    from orchestrator.engine import orchestrate_answer
    result = orchestrate_answer(artist_id, artist_name, q, p, mode=mode)
    return JsonResponse(result)

