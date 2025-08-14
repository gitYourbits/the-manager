from __future__ import annotations

from rest_framework import generics, permissions
from rest_framework.response import Response
from django.core.paginator import Paginator

from kb_personal.models import PersonalKnowledgeDocument


class PersonalKBListView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request, *args, **kwargs):
        qs = PersonalKnowledgeDocument.objects.filter(artist=request.user).order_by('-created_at')
        page = int(request.query_params.get('page', '1'))
        size = int(request.query_params.get('size', '20'))
        paginator = Paginator(qs, size)
        p = paginator.get_page(page)
        items = [
            {
                'id': str(d.id),
                'title': d.title,
                'created_at': d.created_at,
                'source': d.source,
                'tags': d.tags,
            }
            for d in p.object_list
        ]
        return Response({'count': paginator.count, 'page': p.number, 'size': size, 'results': items})

