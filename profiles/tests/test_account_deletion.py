"""Deleting an account also deletes the user's photos."""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase

from chat.models import ChatMessage, ChatRoom


class DeletePhotosTests(TestCase):
    """Photos on Cloudinary go when the account goes."""

    def setUp(self):
        self.user = User.objects.create_user("leaver", password="pw")
        self.other = User.objects.create_user("stays", password="pw")
        self.client.login(username="leaver", password="pw")

        profile = self.user.profile
        profile.profile_image = "profile_images/me"
        profile.save()

        room = ChatRoom.objects.create()
        room.users.add(self.user, self.other)
        ChatMessage.objects.create(
            room=room, sender=self.user, image="chat/mine"
        )
        ChatMessage.objects.create(
            room=room, sender=self.other, image="chat/theirs"
        )

    def test_own_photos_are_destroyed(self):
        with mock.patch("cloudinary.uploader.destroy") as destroy:
            response = self.client.post("/profile/delete/confirm/")

        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(username="leaver").exists())

        destroyed = {call.args[0] for call in destroy.call_args_list}
        self.assertEqual(destroyed, {"profile_images/me", "chat/mine"})

    def test_failed_photo_deletion_does_not_block_account_deletion(self):
        with mock.patch(
            "cloudinary.uploader.destroy", side_effect=OSError("down")
        ):
            self.client.post("/profile/delete/confirm/")

        self.assertFalse(User.objects.filter(username="leaver").exists())
