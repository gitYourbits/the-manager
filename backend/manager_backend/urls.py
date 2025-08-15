"""
URL configuration for manager_backend project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import path, include
from django.http import JsonResponse, HttpRequest
from django.db import connection
from django.conf import settings
import redis

from common.openai_utils import OpenAIClient


def health_view(request: HttpRequest):
	status = {"db": False, "redis": False, "openai": False, "vector_stores": [], "note": ""}
	# DB
	try:
		with connection.cursor() as cur:
			cur.execute("SELECT 1")
			status["db"] = True
	except Exception as e:
		status["note"] += f"db:{e} "
	# Redis
	try:
		r = redis.from_url(settings.CELERY_BROKER_URL)
		r.ping()
		status["redis"] = True
	except Exception as e:
		status["note"] += f"redis:{e} "
	# OpenAI
	try:
		client = OpenAIClient()
		stores = client.list_vector_stores(limit=3)
		status["openai"] = True if stores is not None else False
		status["vector_stores"] = stores or []
	except Exception as e:
		status["note"] += f"openai:{e} "
	return JsonResponse({"ok": status["db"] and status["redis"] and status["openai"], **status})


urlpatterns = [
	path("admin/", admin.site.urls),
	path("api/health/", health_view),
	path("api/", include("api.urls")),
]
