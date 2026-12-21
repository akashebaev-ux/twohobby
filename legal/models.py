"""Records of users agreeing to the terms and privacy policy."""

from django.contrib.auth.models import User
from django.db import models


class Consent(models.Model):
    """
    One agreement by a user, made at sign-up or when the terms change.

    ``version`` is the ``LEGAL_VERSION`` the user agreed to; it is empty
    when only the age was confirmed (before the terms were published).
    """

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="consents",
    )

    version = models.CharField(max_length=20, blank=True)

    adult_confirmed = models.BooleanField(default=False)

    accepted_terms = models.BooleanField(default=False)

    accepted_privacy = models.BooleanField(default=False)

    accepted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-accepted_at"]

    def __str__(self):
        """Return a readable representation of the consent."""

        return f"{self.user} agreed to version {self.version or '-'}"


def has_current_consent(user, version):
    """Whether ``user`` has agreed to terms ``version``."""

    return Consent.objects.filter(
        user=user,
        version=version,
        accepted_terms=True,
        accepted_privacy=True,
    ).exists()
