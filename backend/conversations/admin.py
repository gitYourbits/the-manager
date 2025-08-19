from django.contrib import admin
from .models import Conversation, Message


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
	list_display = ("id", "owner", "title", "created_at", "updated_at")
	list_filter = ("owner",)
	search_fields = ("id", "title", "owner__username", "owner__email")
	ordering = ("-updated_at",)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
	list_display = ("id", "conversation", "role", "short_content", "created_at")
	list_filter = ("role",)
	search_fields = ("id", "content")
	ordering = ("-created_at",)

	def short_content(self, obj):
		return (obj.content or "")[:80]
	short_content.short_description = "content"


