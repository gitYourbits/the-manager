import uuid
from django.db import models
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.search import SearchVectorField
from django.contrib.postgres.indexes import GinIndex
from django.conf import settings


class PersonalKnowledgeDocument(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    artist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="personal_documents")
    title = models.CharField(max_length=255)
    content = models.TextField()
    source = models.CharField(max_length=255, blank=True, default="")
    tags = ArrayField(models.CharField(max_length=64), default=list, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    chunk_id = models.CharField(max_length=128, null=True, blank=True)
    vector_id = models.CharField(max_length=128, null=True, blank=True)
    confidentiality = models.CharField(max_length=32, default="private")
    # Full-text search vector for content
    content_fts = SearchVectorField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["artist", "created_at"], name="pkd_artist_created_idx"),
            GinIndex(fields=["tags"], name="pkd_tags_gin"),
            GinIndex(fields=["content_fts"], name="pkd_content_fts_gin"),
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"PersonalDoc({self.title})"

    def compute_embedding(self) -> list[float]:
        return []

    def upsert_embedding(self) -> None:
        return None


class PersonalKnowledgeChunk(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(PersonalKnowledgeDocument, on_delete=models.CASCADE, related_name="chunks")
    chunk_index = models.IntegerField()
    text = models.TextField()
    start_offset = models.IntegerField(default=0)
    end_offset = models.IntegerField(default=0)
    vector_id = models.CharField(max_length=128, null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = ("document", "chunk_index")
        indexes = [
            models.Index(fields=["document", "chunk_index"], name="pkc_doc_chunk_idx"),
        ]

    def __str__(self) -> str:
        return f"PersonalChunk(doc={self.document_id}, idx={self.chunk_index})"

