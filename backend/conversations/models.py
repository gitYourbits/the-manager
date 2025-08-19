import uuid
from django.db import models
from django.conf import settings


class Conversation(models.Model):
	id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
	owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conversations')
	title = models.CharField(max_length=255, blank=True, default='')
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		indexes = [
			models.Index(fields=['owner', 'created_at'], name='conv_owner_created_idx'),
		]
		ordering = ['-updated_at']

	def __str__(self) -> str:
		return f"Conversation({self.id})"


class Message(models.Model):
	id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
	conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
	role = models.CharField(max_length=16, choices=(('user', 'user'), ('assistant', 'assistant')))
	content = models.TextField()
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		indexes = [
			models.Index(fields=['conversation', 'created_at'], name='msg_conv_created_idx'),
		]
		ordering = ['created_at']

	def __str__(self) -> str:
		return f"Message({self.id})"


