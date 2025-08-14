from django.contrib import admin
from .models import MemoryEntry


@admin.register(MemoryEntry)
class MemoryEntryAdmin(admin.ModelAdmin):
    list_display = ("id", "artist", "type", "salience_score", "created_at")
    search_fields = ("artist__email", "content")
    list_filter = ("type", "created_at")

