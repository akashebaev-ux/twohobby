"""Legal settings available in every template."""

from django.conf import settings


def legal(request):
    """Whether the legal page is live, and the support email."""

    return {
        "LEGAL_PUBLISHED": settings.LEGAL_PUBLISHED,
        "SUPPORT_EMAIL": settings.LEGAL.get("support_email", ""),
    }
