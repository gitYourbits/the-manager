from django.urls import path
from .views import health, docs_upload, docs_list, docs_delete, docs_reindex, run_query, run_query_stream, diag_list_store_files
from rest_framework.routers import DefaultRouter
from memory.views import MemoryViewSet
from accounts.views import RegisterView, LoginView, MeView
from accounts.views import PersonaView
from conversations.views import ConversationViewSet

urlpatterns = [
	path('health/', health, name='api-health'),
	# Auth
	path('auth/register', RegisterView.as_view(), name='auth-register'),
	path('auth/login', LoginView.as_view(), name='auth-login'),
	path('auth/me', MeView.as_view(), name='auth-me'),
	# Persona
	path('persona', PersonaView.as_view(), name='persona'),
	# Docs CRUD
	path('docs/upload', docs_upload, name='docs-upload'),
	path('docs', docs_list, name='docs-list'),
	path('docs/reindex/<uuid:doc_id>', docs_reindex, name='docs-reindex'),
	path('docs/<uuid:doc_id>', docs_delete, name='docs-delete'),
	# Query
	path('query/run', run_query, name='query-run'),
	path('query/stream', run_query_stream, name='query-stream'),
    # Diagnostics
    path('diag/vector-store-files', diag_list_store_files, name='diag-vector-store-files'),
]

router = DefaultRouter()
router.register(r'memory', MemoryViewSet, basename='memory')
router.register(r'conversations', ConversationViewSet, basename='conversations')

urlpatterns += router.urls

