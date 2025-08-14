from django.contrib import admin
from .models import PersonalKnowledgeDocument, PersonalKnowledgeChunk


@admin.register(PersonalKnowledgeDocument)
class PersonalKnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display = ("id", "artist", "title", "source", "confidentiality", "created_at")
    search_fields = ("title", "artist__email")
    list_filter = ("confidentiality", "created_at")


@admin.register(PersonalKnowledgeChunk)
class PersonalKnowledgeChunkAdmin(admin.ModelAdmin):
    list_display = ("id", "document", "chunk_index", "vector_id")
    search_fields = ("document__title",)

