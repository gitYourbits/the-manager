import uuid
from django.db import models
from django.contrib.postgres.indexes import GinIndex


class KnowledgeEntity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    entity_type = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    centroid_vector = models.JSONField(null=True, blank=True)

    class Meta:
        indexes = [
            GinIndex(fields=["metadata"], name="ke_metadata_gin"),
        ]

    def __str__(self) -> str:
        return f"Entity({self.name})"


class KnowledgeRelation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(KnowledgeEntity, on_delete=models.CASCADE, related_name="outgoing_relations")
    target = models.ForeignKey(KnowledgeEntity, on_delete=models.CASCADE, related_name="incoming_relations")
    relation_type = models.CharField(max_length=128)
    weight = models.FloatField(default=1.0)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["relation_type"], name="kr_type_idx"),
        ]

    def __str__(self) -> str:
        return f"Relation({self.source_id}->{self.target_id}:{self.relation_type})"

