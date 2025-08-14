from __future__ import annotations

from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.serializers import RegisterSerializer, LoginSerializer, UserSerializer, PersonaSerializer
from accounts.models import Persona


class RegisterView(generics.CreateAPIView):
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]


class LoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        refresh = RefreshToken.for_user(user)
        return Response({"access": str(refresh.access_token), "refresh": str(refresh)})


class MeView(generics.RetrieveAPIView):
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        return self.request.user


class PersonaView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        p, _ = Persona.objects.get_or_create(artist=request.user, defaults={"data": {}})
        return Response(PersonaSerializer(p).data)

    def put(self, request):
        p, _ = Persona.objects.get_or_create(artist=request.user, defaults={"data": {}})
        ser = PersonaSerializer(instance=p, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(ser.data)

