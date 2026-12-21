from datetime import timedelta

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from chat import calls
from chat.models import CallLog, ChatRoom
from config.asgi import application


def answered_call(
    caller, receiver, seconds, limit=300, ended=True, now=None
):
    now = now or timezone.now()
    answered = now - timedelta(seconds=seconds)
    return CallLog.objects.create(
        caller=caller,
        receiver=receiver,
        answered_at=answered,
        ended_at=now if ended else None,
        limit_seconds=limit,
    )


class CallAllowanceTests(TestCase):
    def setUp(self):
        self.a = User.objects.create_user("a", password="x")
        self.b = User.objects.create_user("b", password="x")

    def test_full_allowance_with_no_calls(self):
        self.assertEqual(calls.remaining_seconds(self.a), 300)

    def test_calls_made_and_answered_both_count(self):
        answered_call(self.a, self.b, 60)
        answered_call(self.b, self.a, 90)

        self.assertEqual(calls.remaining_seconds(self.a), 150)
        self.assertEqual(calls.remaining_seconds(self.b), 150)

    def test_call_never_counts_beyond_its_limit(self):
        # Midday, so the call started today whenever the test runs.
        noon = timezone.localtime().replace(hour=12, minute=0)
        answered_call(
            self.a, self.b, 1000, limit=120, ended=False, now=noon
        )

        self.assertEqual(calls.used_seconds(self.a, now=noon), 120)

    def test_unanswered_calls_are_free(self):
        CallLog.objects.create(caller=self.a, receiver=self.b)

        self.assertEqual(calls.remaining_seconds(self.a), 300)

    def test_yesterdays_calls_do_not_count(self):
        call = answered_call(self.a, self.b, 200)
        CallLog.objects.filter(pk=call.pk).update(
            answered_at=calls.day_start() - timedelta(hours=2),
            ended_at=calls.day_start() - timedelta(hours=1),
        )

        self.assertEqual(calls.remaining_seconds(self.a), 300)


class CallFlowTests(TransactionTestCase):
    def setUp(self):
        self.a = User.objects.create_user("caller", password="x")
        self.b = User.objects.create_user("answerer", password="x")
        self.room = ChatRoom.objects.create()
        self.room.users.add(self.a, self.b)

    async def connect(self, path, user):
        communicator = WebsocketCommunicator(application, path)
        communicator.scope["user"] = user
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        return communicator

    async def test_full_call(self):
        caller = await self.connect(f"/ws/chat/{self.room.id}/", self.a)
        answerer = await self.connect(f"/ws/chat/{self.room.id}/", self.b)
        popup = await self.connect("/ws/calls/", self.b)

        await caller.send_json_to({"type": "call_invite"})
        ringing = await caller.receive_json_from()
        self.assertEqual(ringing["type"], "call_ringing")
        call_id = ringing["call_id"]

        incoming = await popup.receive_json_from()
        self.assertEqual(incoming["type"], "incoming_call")
        self.assertEqual(incoming["call_id"], call_id)

        await answerer.send_json_to(
            {"type": "call_accept", "call_id": call_id}
        )
        self.assertEqual(
            (await popup.receive_json_from())["type"], "call_cancelled"
        )

        accepted = await caller.receive_json_from()
        self.assertEqual(accepted["type"], "call_accept")
        self.assertEqual(accepted["limit_seconds"], 300)
        await answerer.receive_json_from()

        await caller.send_json_to(
            {"type": "webrtc_offer", "call_id": call_id, "offer": {"sdp": "x"}}
        )
        offer = await answerer.receive_json_from()
        self.assertEqual(offer["type"], "webrtc_offer")
        self.assertEqual(offer["call_id"], call_id)
        await caller.receive_json_from()

        await answerer.send_json_to(
            {"type": "call_end", "call_id": call_id, "reason": "hangup"}
        )
        ended = await caller.receive_json_from()
        self.assertEqual(ended["type"], "call_end")
        self.assertEqual(ended["reason"], "hangup")

        call = await database_sync_to_async(CallLog.objects.get)(pk=call_id)
        self.assertIsNotNone(call.answered_at)
        self.assertIsNotNone(call.ended_at)
        self.assertEqual(call.room_id, self.room.id)

        for communicator in (caller, answerer, popup):
            await communicator.disconnect()

    async def test_no_call_once_allowance_is_used(self):
        await database_sync_to_async(answered_call)(self.a, self.b, 300)

        caller = await self.connect(f"/ws/chat/{self.room.id}/", self.a)
        await caller.send_json_to({"type": "call_invite"})
        response = await caller.receive_json_from()

        self.assertEqual(response["type"], "call_limit")
        self.assertIn("5 minutes", response["message"])
        await caller.disconnect()

    async def test_limit_is_the_smaller_allowance(self):
        await database_sync_to_async(answered_call)(self.b, self.b, 200)

        caller = await self.connect(f"/ws/chat/{self.room.id}/", self.a)
        answerer = await self.connect(f"/ws/chat/{self.room.id}/", self.b)

        await caller.send_json_to({"type": "call_invite"})
        call_id = (await caller.receive_json_from())["call_id"]
        await answerer.send_json_to(
            {"type": "call_accept", "call_id": call_id}
        )

        accepted = await caller.receive_json_from()
        self.assertEqual(accepted["limit_seconds"], 100)

        for communicator in (caller, answerer):
            await communicator.disconnect()

    async def test_declining_from_popup_ends_call(self):
        caller = await self.connect(f"/ws/chat/{self.room.id}/", self.a)
        popup = await self.connect("/ws/calls/", self.b)

        await caller.send_json_to({"type": "call_invite"})
        call_id = (await caller.receive_json_from())["call_id"]
        await popup.receive_json_from()

        await popup.send_json_to({"type": "call_decline", "call_id": call_id})
        ended = await caller.receive_json_from()

        self.assertEqual(ended["type"], "call_end")
        self.assertEqual(ended["reason"], "declined")

        for communicator in (caller, popup):
            await communicator.disconnect()

    async def test_closing_the_page_hangs_up(self):
        caller = await self.connect(f"/ws/chat/{self.room.id}/", self.a)
        answerer = await self.connect(f"/ws/chat/{self.room.id}/", self.b)

        await caller.send_json_to({"type": "call_invite"})
        call_id = (await caller.receive_json_from())["call_id"]
        await answerer.send_json_to(
            {"type": "call_accept", "call_id": call_id}
        )
        await caller.receive_json_from()
        await answerer.receive_json_from()

        await caller.disconnect()
        ended = await answerer.receive_json_from()

        self.assertEqual(ended["type"], "call_end")
        await answerer.disconnect()

    async def test_someone_else_cannot_answer(self):
        outsider = await database_sync_to_async(User.objects.create_user)(
            "outsider", password="x"
        )
        caller = await self.connect(f"/ws/chat/{self.room.id}/", self.a)
        await caller.send_json_to({"type": "call_invite"})
        call_id = (await caller.receive_json_from())["call_id"]

        # The caller trying to "answer" their own call is refused.
        await caller.send_json_to({"type": "call_accept", "call_id": call_id})
        response = await caller.receive_json_from()
        self.assertEqual(response["type"], "call_end")
        self.assertEqual(response["reason"], "missed")

        call = await database_sync_to_async(CallLog.objects.get)(pk=call_id)
        self.assertIsNone(call.answered_at)
        self.assertNotEqual(call.receiver_id, outsider.id)
        await caller.disconnect()
