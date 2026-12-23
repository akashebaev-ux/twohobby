"""The legal page and the page for agreeing to updated terms."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import get_language

from chat.calls import CALL_SECONDS, DAILY_CALLS

from .forms import AcceptTermsForm

LEGAL_LANGUAGES = ("en", "ru", "kk", "sv")


def _details():
    """The operator's details, with gaps marked until they are filled."""

    return {
        key: value or None
        for key, value in settings.LEGAL.items()
    }


def legal_page(request):
    """
    Terms of Service, Privacy Policy, Cookies and Community Rules on one
    page, in the visitor's language.

    Until ``LEGAL_PUBLISHED`` is on, only staff can see it (as a draft).
    """

    if not settings.LEGAL_PUBLISHED and not request.user.is_staff:
        raise Http404

    language = (get_language() or "en").split("-")[0]

    if language not in LEGAL_LANGUAGES:
        language = "en"

    return render(request, "legal/legal.html", {
        "legal": _details(),
        "legal_version": settings.LEGAL_VERSION,
        "text_template": f"legal/text_{language}.html",
        "is_draft": not settings.LEGAL_PUBLISHED,
        "daily_calls": DAILY_CALLS,
        "call_minutes": CALL_SECONDS // 60,
    })


@login_required
def accept_terms(request):
    """Agree to new or changed terms before continuing."""

    next_url = request.GET.get("next") or request.POST.get("next") or "/"

    if not url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = "/"

    if not settings.LEGAL_PUBLISHED:
        return redirect(next_url)

    if request.method == "POST":
        form = AcceptTermsForm(request.POST)

        if form.is_valid():
            form.save_consent(request.user)
            request.session["legal_version"] = settings.LEGAL_VERSION
            return redirect(next_url)
    else:
        form = AcceptTermsForm()

    return render(request, "legal/accept.html", {
        "form": form,
        "next": next_url,
    })
