"""Remove a user's uploaded photos when their account is deleted.

Deleting a user removes their rows from the database, but the photos
themselves live on Cloudinary and stay there unless we delete them.
"""

import logging

import cloudinary.uploader

logger = logging.getLogger(__name__)


def collect_user_photos(user):
    """
    Return the photos to remove for ``user``, gathered before the
    account is deleted (afterwards the rows that point at them are gone).

    Returns a list of ``(kind, reference)`` tuples: ``("cloudinary",
    resource)`` for Cloudinary fields and ``("storage", file)`` for
    ordinary file fields.
    """

    from chat.models import ChatMessage
    from rides.models import Ride

    photos = []

    profile = getattr(user, "profile", None)

    if profile is not None and profile.profile_image:
        photos.append(("cloudinary", profile.profile_image))

    for message in ChatMessage.objects.filter(
        sender=user
    ).exclude(image="").exclude(image__isnull=True):
        photos.append(("cloudinary", message.image))

    for ride in Ride.objects.filter(driver=user).exclude(car_image=""):
        photos.append(("storage", ride.car_image))

    return photos


def delete_photos(photos):
    """
    Delete each photo from where it is stored.

    A photo that cannot be deleted is logged and skipped, so one failure
    never stops the account from being deleted.
    """

    for kind, reference in photos:
        try:
            if kind == "cloudinary":
                public_id = getattr(reference, "public_id", None)

                if public_id:
                    cloudinary.uploader.destroy(
                        public_id,
                        resource_type=getattr(
                            reference, "resource_type", None
                        ) or "image",
                        invalidate=True,
                    )
            else:
                reference.storage.delete(reference.name)
        except Exception:  # noqa: BLE001 - never block account deletion
            logger.exception("Could not delete photo %r", reference)
