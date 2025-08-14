from django.contrib import admin
from .models import User, Persona


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("id", "email", "username", "is_staff", "is_superuser")
    search_fields = ("email", "username")
    list_filter = ("is_staff", "is_superuser")


@admin.register(Persona)
class PersonaAdmin(admin.ModelAdmin):
    list_display = ("artist",)

