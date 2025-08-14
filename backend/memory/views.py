from __future__ import annotations

from typing import Any

from rest_framework import viewsets, permissions, serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from memory.models import MemoryEntry, MemoryType
from memory.services import get_relevant


class MemorySerializer(serializers.ModelSerializer):
    class Meta:
        model = MemoryEntry
        fields = [
            "id",
            "artist",
            "type",
            "content",
            "metadata",
            "salience_score",
            "created_at",
        ]
        read_only_fields = ["id", "salience_score", "created_at", "artist"]


class IsOwner(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        return getattr(obj, "artist_id", None) == getattr(request.user, "id", None)


class MemoryViewSet(viewsets.ModelViewSet):
    serializer_class = MemorySerializer
    permission_classes = [permissions.IsAuthenticated, IsOwner]

    def get_queryset(self):
        return MemoryEntry.objects.filter(artist=self.request.user).order_by("-created_at")

    def perform_create(self, serializer):
        serializer.save(artist=self.request.user)

    @action(detail=False, methods=["get"], url_path="relevant")
    def relevant(self, request):
        query = request.query_params.get("q", "")
        top_m = int(request.query_params.get("top_m", "3"))
        items = get_relevant(str(request.user.id), query, top_m=top_m)
        return Response({"items": items})

