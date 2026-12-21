"""Live call translation: browser -> server -> our translator -> back."""

import json
import struct

from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings

from chat import interpreter
from chat.models import ChatRoom
from config.asgi import application

TOKEN = "test-translator-token"


@override_settings(INTERPRETER_TOKEN=TOKEN)
class InterpreterTests(TransactionTestCase):
    def setUp(self):
        interpreter._state.update(last_seen=0.0, connected=0)
        self.a = User.objects.create_user("speaker", password="x")
        self.b = User.objects.create_user("listener", password="x")
        self.room = ChatRoom.objects.create()
        self.room.users.add(self.a, self.b)

    async def connect(self, user):
        communicator = WebsocketCommunicator(
            application, f"/ws/chat/{self.room.id}/"
        )
        communicator.scope["user"] = user
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        return communicator

    async def connect_worker(self, token=TOKEN):
        worker = WebsocketCommunicator(
            application,
            "/ws/interpreter/",
            headers=[(b"x-interpreter-token", token.encode())],
        )
        connected, _ = await worker.connect()
        return worker, connected

    async def start_call(self):
        """Speaker calls, listener answers; returns both and the call id."""

        speaker = await self.connect(self.a)
        listener = await self.connect(self.b)

        await speaker.send_json_to({"type": "call_invite"})
        call_id = (await speaker.receive_json_from())["call_id"]
        await listener.send_json_to(
            {"type": "call_accept", "call_id": call_id}
        )
        await speaker.receive_json_from()   # call_accept
        await listener.receive_json_from()  # call_accept
        return speaker, listener, call_id

    async def audio_for_worker(self, worker):
        """The next audio the worker receives, skipping "wake" messages."""

        while True:
            message = await worker.receive_output()

            if message.get("bytes") is not None:
                return message["bytes"]

            self.assertEqual(json.loads(message["text"])["type"], "wake")

    async def drain_wakes(self, worker):
        while not await worker.receive_nothing():
            message = await worker.receive_from()
            self.assertEqual(json.loads(message)["type"], "wake")

    async def test_call_wakes_the_translator(self):
        """The models load while the phone rings."""

        worker, _ = await self.connect_worker()
        caller = await self.connect(self.a)

        await caller.send_json_to({"type": "call_invite"})
        self.assertEqual(
            (await caller.receive_json_from())["type"], "call_ringing"
        )
        self.assertEqual(
            json.loads(await worker.receive_from()), {"type": "wake"}
        )

        await caller.disconnect()
        await worker.disconnect()

    async def test_worker_needs_the_token(self):
        worker, connected = await self.connect_worker("wrong")
        self.assertFalse(connected)
        self.assertFalse(interpreter.worker_online())

    async def announce(self, communicator, call_id, language):
        await communicator.send_json_to({
            "type": "call_language", "call_id": call_id,
            "language": language,
        })

    async def status_of(self, communicator):
        """The translate_status and translate_stream a page receives."""

        status = await communicator.receive_json_from()
        stream = await communicator.receive_json_from()
        self.assertEqual(status["type"], "translate_status")
        self.assertEqual(stream["type"], "translate_stream")
        return status, stream

    async def test_same_language_is_a_plain_call(self):
        worker, _ = await self.connect_worker()
        speaker, listener, call_id = await self.start_call()

        await self.announce(speaker, call_id, "ru")
        await self.announce(listener, call_id, "ru")

        for page in (speaker, listener):
            status, stream = await self.status_of(page)
            self.assertEqual(status["status"], "same")
            self.assertFalse(stream["enabled"])

        await self.drain_wakes(worker)
        await speaker.send_to(bytes_data=b"\x01\x00" * 50)
        self.assertTrue(await worker.receive_nothing())

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()

    async def test_translator_offline(self):
        speaker, listener, call_id = await self.start_call()

        await self.announce(speaker, call_id, "en")
        await self.announce(listener, call_id, "ru")

        for page in (speaker, listener):
            status, stream = await self.status_of(page)
            self.assertEqual(status["status"], "offline")
            self.assertFalse(stream["enabled"])

        await speaker.disconnect()
        await listener.disconnect()

    async def test_different_languages_translate_both_ways(self):
        worker, connected = await self.connect_worker()
        self.assertTrue(connected)

        speaker, listener, call_id = await self.start_call()

        # Each page says its language when the call connects; no button.
        await self.announce(speaker, call_id, "en")
        await self.announce(listener, call_id, "ru")

        for page, mine, theirs in (
            (speaker, "en", "ru"), (listener, "ru", "en"),
        ):
            status, stream = await self.status_of(page)
            self.assertEqual(status["status"], "on")
            self.assertEqual(status["language"], mine)
            self.assertEqual(status["other_language"], theirs)
            self.assertTrue(stream["enabled"])

        # The speaker's microphone goes to the translator, with the
        # speaker's own language as the hint.
        pcm = struct.pack("<4h", 1, -1, 2, -2)
        await speaker.send_to(bytes_data=pcm)

        message = await self.audio_for_worker(worker)
        (size,) = struct.unpack(">I", message[:4])
        header = json.loads(message[4:4 + size])
        self.assertEqual(message[4 + size:], pcm)
        self.assertEqual(header["listener"], self.b.id)
        self.assertEqual(header["speaker"], self.a.id)
        self.assertEqual(header["source"], "en")
        self.assertEqual(header["target"], "ru")
        self.assertEqual(header["call_id"], call_id)

        # And the other way round.
        await listener.send_to(bytes_data=pcm)
        back = await self.audio_for_worker(worker)
        (size,) = struct.unpack(">I", back[:4])
        back_header = json.loads(back[4:4 + size])
        self.assertEqual(back_header["source"], "ru")
        self.assertEqual(back_header["target"], "en")

        await worker.send_to(text_data=json.dumps({
            "type": "result",
            **header,
            "text": "Hello",
            "translation": "Привет",
            "language": "en",
            "audio": "UklGRg==",
        }))

        heard = await listener.receive_json_from()
        self.assertEqual(heard["type"], "translation")
        self.assertEqual(heard["translation"], "Привет")
        self.assertEqual(heard["audio"], "UklGRg==")

        echo = await speaker.receive_json_from()
        self.assertEqual(echo["type"], "translation_echo")
        self.assertEqual(echo["text"], "Hello")
        self.assertNotIn("audio", echo)

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()

        self.assertFalse(interpreter.worker_online())

    async def test_audio_after_the_call_is_not_forwarded(self):
        worker, _ = await self.connect_worker()
        speaker, listener, call_id = await self.start_call()

        await self.announce(speaker, call_id, "kk")
        await self.announce(listener, call_id, "en")
        await self.status_of(speaker)
        await self.status_of(listener)

        await listener.send_json_to(
            {"type": "call_end", "call_id": call_id, "reason": "hangup"}
        )
        await speaker.receive_json_from()  # call_end
        await self.drain_wakes(worker)

        await speaker.send_to(bytes_data=b"\x00\x01" * 100)
        self.assertTrue(await worker.receive_nothing())

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()

    async def test_cannot_join_someone_elses_call(self):
        worker, _ = await self.connect_worker()
        speaker, listener, call_id = await self.start_call()

        await self.announce(listener, call_id + 1, "ru")
        self.assertTrue(await listener.receive_nothing())
        self.assertTrue(await speaker.receive_nothing())

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()
