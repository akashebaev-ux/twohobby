"""Admin for consent records (read-only: they are evidence)."""

from django.contrib import admin

from .models import Consent


@admin.register(Consent)
class ConsentAdmin(admin.ModelAdmin):
    """List of who agreed to what, and when."""

    list_display = (
        "user",
        "version",
        "adult_confirmed",
        "accepted_terms",
        "accepted_privacy",
        "accepted_at",
    )
    list_filter = ("version",)
    search_fields = ("user__username",)

    def has_add_permission(self, request):
        """Consents only come from users themselves."""

        return False

    def has_change_permission(self, request, obj=None):
        """Consents cannot be edited."""

        return False
