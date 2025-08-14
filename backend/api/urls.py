from django.urls import path
from .views import health, upload_global, upload_personal, run_query
from rest_framework.routers import DefaultRouter
from memory.views import MemoryViewSet
from accounts.views import RegisterView, LoginView, MeView
from accounts.views import PersonaView
from kb_personal.views import PersonalKBListView

urlpatterns = [
    path('health/', health, name='api-health'),
    path('upload/global/', upload_global, name='upload-global'),
    path('upload/personal/', upload_personal, name='upload-personal'),
    # KB aliases matching spec
    path('kb/global/ingest', upload_global, name='kb-global-ingest'),
    path('kb/personal/ingest', upload_personal, name='kb-personal-ingest'),
    # Auth
    path('auth/register', RegisterView.as_view(), name='auth-register'),
    path('auth/login', LoginView.as_view(), name='auth-login'),
    path('auth/me', MeView.as_view(), name='auth-me'),
    # Persona
    path('persona', PersonaView.as_view(), name='persona'),
    # KB list
    path('kb/personal/list', PersonalKBListView.as_view(), name='kb-personal-list'),
    # Query
    path('query/run', run_query, name='query-run'),
]

router = DefaultRouter()
router.register(r'memory', MemoryViewSet, basename='memory')

urlpatterns += router.urls

