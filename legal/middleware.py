"""Ask signed-in users to accept the terms when they are new or change."""

from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from .models import has_current_consent

# Pages that must keep working before the user has agreed.
EXEMPT_PREFIXES = (
    "/legal/",
    "/accounts/logout/",
    "/i18n/",
    "/jsi18n/",
    "/static/",
    "/media/",
    "/maps/",
    "/admin/",
    "/profile/delete/",
)


class ConsentMiddleware:
    """
    Once the terms are published, a signed-in user who has not agreed to
    the current version is sent to the agreement page first.

    Only page loads are redirected; background requests from scripts
    pass through, so nothing breaks while the page is open.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._needs_consent(request):
            url = reverse("legal_accept")
            return redirect(
                f"{url}?{urlencode({'next': request.get_full_path()})}"
            )

        return self.get_response(request)

    @staticmethod
    def _needs_consent(request):
        if not settings.LEGAL_PUBLISHED:
            return False

        user = getattr(request, "user", None)

        if user is None or not user.is_authenticated:
            return False

        if request.method != "GET":
            return False

        if "text/html" not in request.headers.get("Accept", ""):
            return False

        if request.path.startswith(EXEMPT_PREFIXES):
            return False

        version = settings.LEGAL_VERSION

        if request.session.get("legal_version") == version:
            return False

        if has_current_consent(user, version):
            request.session["legal_version"] = version
            return False

        return True
