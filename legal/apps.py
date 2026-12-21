"""Application configuration for the legal app."""

from django.apps import AppConfig


class LegalConfig(AppConfig):
    """Terms, privacy policy and users' consent to them."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "legal"
