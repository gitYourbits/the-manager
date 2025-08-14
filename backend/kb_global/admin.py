from django.contrib import admin
from .models import GlobalKnowledgeDocument, GlobalKnowledgeChunk


@admin.register(GlobalKnowledgeDocument)
class GlobalKnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "source", "created_at")
    search_fields = ("title", "source")
    list_filter = ("created_at",)


@admin.register(GlobalKnowledgeChunk)
class GlobalKnowledgeChunkAdmin(admin.ModelAdmin):
    list_display = ("id", "document", "chunk_index", "vector_id")
    search_fields = ("document__title",)

