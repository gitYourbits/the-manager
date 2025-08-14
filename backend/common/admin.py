from django.contrib import admin
from .models import KnowledgeEntity, KnowledgeRelation


@admin.register(KnowledgeEntity)
class KnowledgeEntityAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "entity_type")
    search_fields = ("name", "entity_type")


@admin.register(KnowledgeRelation)
class KnowledgeRelationAdmin(admin.ModelAdmin):
    list_display = ("id", "source", "target", "relation_type", "weight")
    search_fields = ("relation_type",)

