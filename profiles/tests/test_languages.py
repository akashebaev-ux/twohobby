import json
from datetime import timedelta

from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone, translation

from chat.models import CallLog, ChatRoom
from config.asgi import application


class InterfaceLanguageTests(TestCase):
    def landing(self, **extra):
        return self.client.get(reverse("landing"), **extra)

    def test_four_languages_are_offered(self):
        self.assertEqual(
            [code for code, _name in settings.LANGUAGES],
            ["en", "ru", "kk", "sv"],
        )

    def test_english_by_default(self):
        response = self.landing()

        self.assertContains(response, '<html lang="en">')
        self.assertContains(response, "REGISTER")

    def test_browser_language_is_used(self):
        response = self.landing(HTTP_ACCEPT_LANGUAGE="ru-RU,ru;q=0.9")

        self.assertContains(response, '<html lang="ru">')
        self.assertContains(response, "РЕГИСТРАЦИЯ")

    def test_chosen_language_is_remembered(self):
        response = self.client.post(
            reverse("set_language"),
            {"language": "kk", "next": reverse("landing")},
        )

        self.assertRedirects(response, reverse("landing"))
        self.assertEqual(
            response.cookies[settings.LANGUAGE_COOKIE_NAME].value, "kk"
        )

        page = self.landing(HTTP_ACCEPT_LANGUAGE="sv")
        self.assertContains(page, "ТІРКЕЛУ")

    def test_swedish(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "sv"

        self.assertContains(self.landing(), "REGISTRERA")

    def test_script_translations(self):
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "kk"
        response = self.client.get(reverse("javascript-catalog"))

        # The catalog is JSON, so letters arrive as \u escapes.
        self.assertContains(response, json.dumps("Қоңырау аяқталды")[1:-1])

    def test_language_switcher_on_pages(self):
        user = User.objects.create_user("reader", password="x")
        self.client.force_login(user)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "ru"

        response = self.client.get(reverse("rides:ride_home"))

        self.assertContains(response, 'name="language"')
        self.assertContains(response, "Заказать поездку")

    def test_plural_forms(self):
        from django.utils.translation import ngettext

        with translation.override("ru"):
            self.assertEqual(
                ngettext(
                    "%(drivers)s driver", "%(drivers)s drivers", 5
                ) % {"drivers": 5},
                "5 водителей",
            )
            self.assertEqual(
                ngettext(
                    "%(drivers)s driver", "%(drivers)s drivers", 3
                ) % {"drivers": 3},
                "3 водителя",
            )


class CallMessageLanguageTests(TransactionTestCase):
    def test_call_limit_message_in_chosen_language(self):
        caller = User.objects.create_user("caller", password="x")
        other = User.objects.create_user("other", password="x")
        room = ChatRoom.objects.create()
        room.users.add(caller, other)
        now = timezone.localtime().replace(hour=12, minute=0)

        for _ in range(2):
            CallLog.objects.create(
                caller=caller,
                receiver=other,
                answered_at=now - timedelta(minutes=3),
                ended_at=now,
                limit_seconds=180,
            )

        async def run():
            communicator = WebsocketCommunicator(
                application,
                f"/ws/chat/{room.id}/",
                headers=[
                    (b"cookie", b"django_language=ru"),
                ],
            )
            communicator.scope["user"] = caller
            await communicator.connect()
            await communicator.send_json_to({"type": "call_invite"})
            response = await communicator.receive_json_from()
            await communicator.disconnect()
            return response

        from asgiref.sync import async_to_sync

        response = async_to_sync(run)()

        self.assertEqual(response["type"], "call_limit")
        self.assertIn("все звонки", response["message"])
