import uuid
from django.db import models
from django.conf import settings


class RetrievalLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    artist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="retrieval_logs")
    query = models.TextField()
    intent = models.CharField(max_length=64, blank=True, default="")
    used_chunks = models.JSONField(default=dict, blank=True)
    used_memories = models.JSONField(default=dict, blank=True)
    response_summary = models.TextField(blank=True, default="")
    token_usage = models.JSONField(default=dict, blank=True)
    latency_ms = models.IntegerField(default=0)
    agentic_score = models.FloatField(null=True, blank=True)
    agentic_pass = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Optional: doc targeting diagnostics
    target_documents = models.JSONField(default=list, blank=True)
    chunk_budget = models.IntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=["artist", "created_at"], name="rl_artist_created_idx"),
        ]
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"RetrievalLog({self.id})"

