from __future__ import annotations

from django.contrib.auth import authenticate, get_user_model
from rest_framework import serializers

from accounts.models import Persona


User = get_user_model()


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = ("email", "username", "password")

    def create(self, validated_data):
        user = User.objects.create_user(
            email=validated_data["email"],
            username=validated_data["username"],
            password=validated_data["password"],
        )
        Persona.objects.create(artist=user, data={
            "tone": "professional",
            "risk_profile": "moderate",
            "communication_style": "concise",
            "intervention_level": "advisory",
            "brand_values": ["quality", "authenticity"],
        })
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, data):
        # authenticate expects username even when USERNAME_FIELD='email'
        user = authenticate(username=data["email"], password=data["password"])
        if not user:
            raise serializers.ValidationError("Invalid credentials")
        data["user"] = user
        return data


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "email", "username", "is_staff")


class PersonaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Persona
        fields = ("data",)

