from django.contrib import admin
from .models import RetrievalLog


@admin.register(RetrievalLog)
class RetrievalLogAdmin(admin.ModelAdmin):
    list_display = ("id", "artist", "intent", "latency_ms", "created_at")
    search_fields = ("artist__email", "query", "intent")
    list_filter = ("intent", "created_at")

