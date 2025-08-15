from django.contrib import admin
from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
	list_display = ("title", "scope", "owner", "status", "created_at")
	list_filter = ("scope", "status")
	search_fields = ("title", "sha256", "openai_file_id")
