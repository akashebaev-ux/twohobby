"""Consent checkboxes for sign-up and for agreeing to updated terms."""

from django import forms
from django.conf import settings
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from .models import Consent


def _legal_link(anchor, text):
    """A link to a section of the legal page that opens in a new tab."""

    return format_html(
        '<a href="{}#{}" target="_blank" rel="noopener">{}</a>',
        reverse("legal"),
        anchor,
        text,
    )


class ConsentFieldsMixin(forms.Form):
    """
    The age confirmation, plus agreement to the terms and the privacy
    policy once they are published.
    """

    adult = forms.BooleanField(
        required=True,
        label=gettext_lazy("I am 18 years old or older"),
        error_messages={
            "required": gettext_lazy(
                "You must be at least 18 to use TwoHobby."
            ),
        },
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if not settings.LEGAL_PUBLISHED:
            return

        self.fields["accept_terms"] = forms.BooleanField(
            required=True,
            label=format_html(
                _("I have read and agree to the {terms} and the "
                  "{rules}."),
                terms=_legal_link("terms", _("Terms of Service")),
                rules=_legal_link("community", _("Community Rules")),
            ),
            error_messages={
                "required": _("Please agree to the Terms of Service."),
            },
        )

        self.fields["accept_privacy"] = forms.BooleanField(
            required=True,
            label=format_html(
                _("I have read the {policy} and agree to TwoHobby "
                  "processing my personal data as it describes, "
                  "including storing it with the providers outside "
                  "Kazakhstan listed there."),
                policy=_legal_link("privacy", _("Privacy Policy")),
            ),
            error_messages={
                "required": _(
                    "Please agree to the processing of your personal "
                    "data."
                ),
            },
        )

    def save_consent(self, user):
        """Record what the user agreed to."""

        published = settings.LEGAL_PUBLISHED

        return Consent.objects.create(
            user=user,
            version=settings.LEGAL_VERSION if published else "",
            adult_confirmed=self.cleaned_data.get("adult", False),
            accepted_terms=bool(self.cleaned_data.get("accept_terms")),
            accepted_privacy=bool(
                self.cleaned_data.get("accept_privacy")
            ),
        )


class SignupConsentForm(ConsentFieldsMixin):
    """Extra fields allauth adds to its sign-up form."""

    def signup(self, request, user):
        """Called by allauth once the new user is saved."""

        self.save_consent(user)

        if settings.LEGAL_PUBLISHED:
            request.session["legal_version"] = settings.LEGAL_VERSION


class AcceptTermsForm(ConsentFieldsMixin):
    """Shown to existing users when the terms are new or have changed."""
