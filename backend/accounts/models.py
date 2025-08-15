from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    email = models.EmailField(unique=True)
    is_admin = models.BooleanField(default=False)
    openai_vector_store_id = models.CharField(max_length=128, blank=True, default="")

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    def __str__(self):
        return self.email


class Persona(models.Model):
    artist = models.OneToOneField(User, on_delete=models.CASCADE, related_name="persona")
    data = models.JSONField(default=dict, blank=True)

    def __str__(self) -> str:
        return f"Persona({self.artist_id})"

