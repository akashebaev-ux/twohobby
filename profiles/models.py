"""Database models for user profiles and matching preferences."""


from cloudinary.models import CloudinaryField
from django.contrib.auth.models import User
from django.db import models
from django.utils.translation import gettext_lazy as _

GENDER_CHOICES = (
    ("male", _("Male")),
    ("female", _("Female")),
    ("other", _("Other")),
)

LOOKING_FOR_CHOICES = (
    ("male", _("Male")),
    ("female", _("Female")),
    ("everyone", _("Everyone")),
)


class Profile(models.Model):
    """
    Stores a dating profile related to a
    :model:`auth.User`.
    """

    user = models.OneToOneField(
        User, on_delete=models.CASCADE, related_name="profile"
    )
    display_name = models.CharField(max_length=100, blank=True)
    age = models.PositiveIntegerField(null=True, blank=True)
    bio = models.TextField(max_length=500)
    location = models.CharField(max_length=100)
    latitude = models.FloatField(
        null=True,
        blank=True
    )
    longitude = models.FloatField(
        null=True,
        blank=True
    )
    gender = models.CharField(
        max_length=20,
        choices=GENDER_CHOICES
    )
    looking_for = models.CharField(
        max_length=20,
        choices=LOOKING_FOR_CHOICES
    )
    profile_image = CloudinaryField(
        "Profile Image",
        folder="profile_images",
        blank=True,
        null=True,
    )
    created_on = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        """Return the profile display name."""

        return self.display_name
