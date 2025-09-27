import uuid
from django.db import models
from django.conf import settings


class MemoryType(models.TextChoices):
    SHORT_TERM = "short_term", "Short Term"
    EPISODIC = "episodic", "Episodic"
    LONG_TERM = "long_term", "Long Term"
    BLOCK = "block", "Block"


class MemoryEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    artist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memories")
    type = models.CharField(max_length=32, choices=MemoryType.choices)
    content = models.TextField()
    metadata = models.JSONField(default=dict, blank=True)
    salience_score = models.FloatField(default=0.0)
    embedding_vector = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # For intra-chat blocks and episodics
    conversation_id = models.UUIDField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["artist", "created_at"], name="mem_artist_created_idx"),
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Memory({self.type})"

    def compute_embedding(self) -> list[float]:
        return []

    def upsert_embedding(self) -> None:
        return None

