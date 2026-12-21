"""Tests for reporting users."""

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from chat.models import ChatRoom
from matches.models import BlockedUser, LikePost, Report


@override_settings(REPORTS_EMAIL="team@example.com")
class ReportTests(TestCase):
    """Reporting from a profile, a chat and a post."""

    def setUp(self):
        self.me = User.objects.create_user("me", password="pw")
        self.them = User.objects.create_user("them", password="pw")
        self.client.login(username="me", password="pw")

    def url(self, query=""):
        return f"/matches/report/{self.them.id}/{query}"

    def test_form_shows_reasons(self):
        response = self.client.get(self.url())

        self.assertContains(response, "Harassment or threats")
        self.assertContains(response, 'name="also_block"')

    def test_report_from_profile_blocks_and_emails(self):
        response = self.client.post(self.url(), {
            "reason": "harassment",
            "details": "Keeps messaging me",
            "also_block": "on",
        })

        self.assertRedirects(
            response, "/nearby/", fetch_redirect_response=False
        )
        report = Report.objects.get()
        self.assertEqual(report.reporter, self.me)
        self.assertEqual(report.reported_username, "them")
        self.assertTrue(BlockedUser.objects.filter(
            blocker=self.me, blocked=self.them
        ).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("them", mail.outbox[0].subject)

    def test_report_without_blocking(self):
        self.client.post(self.url(), {"reason": "spam"})
        self.client.post(self.url(), {"reason": "scam"})

        self.assertEqual(Report.objects.count(), 1)
        self.assertFalse(BlockedUser.objects.exists())

    def test_report_from_shared_chat_keeps_room(self):
        room = ChatRoom.objects.create()
        room.users.add(self.me, self.them)

        self.client.post(self.url(f"?room={room.id}"), {
            "reason": "inappropriate",
            "room": room.id,
        })

        self.assertEqual(Report.objects.get().room, room)

    def test_room_of_other_people_is_ignored(self):
        stranger = User.objects.create_user("stranger")
        room = ChatRoom.objects.create()
        room.users.add(stranger, self.them)

        self.client.post(self.url(), {"reason": "other", "room": room.id})

        self.assertIsNone(Report.objects.get().room)

    def test_report_from_post(self):
        post = LikePost.objects.create(author=self.them, body="hi")

        response = self.client.post(self.url(f"?post={post.id}"), {
            "reason": "inappropriate",
            "post": post.id,
        })

        self.assertRedirects(
            response, "/matches/likes/", fetch_redirect_response=False
        )
        self.assertEqual(Report.objects.get().post, post)

    def test_cannot_report_yourself(self):
        self.client.post(f"/matches/report/{self.me.id}/", {
            "reason": "other",
        })

        self.assertFalse(Report.objects.exists())

    def test_report_survives_account_deletion(self):
        self.client.post(self.url(), {"reason": "fake"})
        self.them.delete()

        report = Report.objects.get()
        self.assertIsNone(report.reported_user)
        self.assertEqual(report.reported_username, "them")

    def test_old_reports_are_purged(self):
        old = Report.objects.create(
            reported_username="x", reason="other"
        )
        Report.objects.filter(id=old.id).update(
            created_on=timezone.now() - timedelta(days=400)
        )

        self.client.post(self.url(), {"reason": "other"})

        self.assertFalse(Report.objects.filter(id=old.id).exists())
        self.assertEqual(Report.objects.count(), 1)

    def test_email_failure_still_saves_report(self):
        with mock.patch(
            "matches.views.send_mail", side_effect=OSError("smtp down")
        ):
            self.client.post(self.url(), {"reason": "other"})

        self.assertEqual(Report.objects.count(), 1)
