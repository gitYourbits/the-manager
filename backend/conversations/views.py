from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.shortcuts import get_object_or_404

from .models import Conversation, Message
from .serializers import ConversationSerializer, MessageSerializer


class ConversationViewSet(viewsets.ModelViewSet):
	permission_classes = [permissions.IsAuthenticated]
	serializer_class = ConversationSerializer

	def get_queryset(self):
		return Conversation.objects.filter(owner=self.request.user)

	def perform_create(self, serializer):
		serializer.save(owner=self.request.user)

	def perform_destroy(self, instance):
		# Only delete conversation + messages. RetrievalLog and MemoryEntry are not touched.
		instance.delete()

	@action(detail=True, methods=['post'])
	def message(self, request, pk=None):
		conv = get_object_or_404(Conversation, id=pk, owner=request.user)
		role = request.data.get('role', 'user')
		content = request.data.get('content', '')
		if role not in ('user', 'assistant') or not content:
			return Response({'error': 'invalid'}, status=status.HTTP_400_BAD_REQUEST)
		msg = Message.objects.create(conversation=conv, role=role, content=content)
		return Response(MessageSerializer(msg).data)


