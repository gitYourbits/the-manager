import uuid
from django.db import models
from django.conf import settings
from django.contrib.postgres.fields import ArrayField


class Document(models.Model):
	SCOPE_GLOBAL = "global"
	SCOPE_PERSONAL = "personal"
	SCOPE_CHOICES = (
		(SCOPE_GLOBAL, "Global"),
		(SCOPE_PERSONAL, "Personal"),
	)

	STATUS_UPLOADED = "uploaded"
	STATUS_INDEXED = "indexed"
	STATUS_FAILED = "failed"
	STATUS_CHOICES = (
		(STATUS_UPLOADED, "Uploaded"),
		(STATUS_INDEXED, "Indexed"),
		(STATUS_FAILED, "Failed"),
	)

	id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
	title = models.CharField(max_length=255)
	owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="documents")
	scope = models.CharField(max_length=16, choices=SCOPE_CHOICES, default=SCOPE_GLOBAL)
	mime_type = models.CharField(max_length=128, blank=True, default="")
	size_bytes = models.BigIntegerField(default=0)
	sha256 = models.CharField(max_length=64, db_index=True)
	tags = ArrayField(models.CharField(max_length=64), default=list, blank=True)
	metadata = models.JSONField(default=dict, blank=True)

	openai_file_id = models.CharField(max_length=128, blank=True, default="")
	openai_vector_store_id = models.CharField(max_length=128, blank=True, default="")

	status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_UPLOADED)
	created_at = models.DateTimeField(auto_now_add=True)
	updated_at = models.DateTimeField(auto_now=True)

	class Meta:
		indexes = [
			models.Index(fields=["owner", "created_at"]),
		]

	def __str__(self) -> str:
		return f"{self.title} ({self.scope})"


class VectorStoreBinding(models.Model):
	"""Persists OpenAI vector store IDs per scope and owner (owner null for global)."""
	SCOPE_GLOBAL = Document.SCOPE_GLOBAL
	SCOPE_PERSONAL = Document.SCOPE_PERSONAL

	id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
	scope = models.CharField(max_length=16, choices=Document.SCOPE_CHOICES)
	owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE, related_name="vector_stores")
	vector_store_id = models.CharField(max_length=128, unique=True)
	created_at = models.DateTimeField(auto_now_add=True)

	class Meta:
		constraints = [
			models.UniqueConstraint(fields=["scope", "owner"], name="unique_scope_owner_store"),
		]

	def __str__(self) -> str:
		return f"VS({self.scope}:{self.owner_id or 'global'})"
