"""Forms for creating and updating user profiles."""


from django import forms
from django.utils.translation import gettext_lazy as _
from .models import Profile


class ProfileForm(forms.ModelForm):
    """Form for editing user profile information."""

    class Meta:
        model = Profile
        fields = [
            "display_name",
            "age",
            "bio",
            "location",
            "gender",
            "looking_for",
            "profile_image",
        ]
        labels = {
            "display_name": _("Display name"),
            "age": _("Age"),
            "bio": _("Bio"),
            "location": _("Location"),
            "gender": _("Gender"),
            "looking_for": _("Looking for"),
            "profile_image": _("Profile image"),
        }
