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

    async def test_worker_needs_the_token(self):
        worker, connected = await self.connect_worker("wrong")
        self.assertFalse(connected)
        self.assertFalse(interpreter.worker_online())

    async def test_translator_offline(self):
        speaker, listener, call_id = await self.start_call()

        await listener.send_json_to({
            "type": "translate", "call_id": call_id,
            "enabled": True, "language": "ru",
        })
        status = await listener.receive_json_from()
        self.assertEqual(status["status"], "offline")
        self.assertTrue(await speaker.receive_nothing())

        await speaker.disconnect()
        await listener.disconnect()

    async def test_phrase_is_translated_for_the_listener(self):
        worker, connected = await self.connect_worker()
        self.assertTrue(connected)
        self.assertTrue(interpreter.worker_online())

        speaker, listener, call_id = await self.start_call()

        # The listener wants to hear the speaker in Russian.
        await listener.send_json_to({
            "type": "translate", "call_id": call_id,
            "enabled": True, "language": "ru",
        })
        self.assertEqual(
            (await listener.receive_json_from())["status"], "on"
        )
        stream = await speaker.receive_json_from()
        self.assertEqual(stream["type"], "translate_stream")
        self.assertTrue(stream["enabled"])

        # The speaker's page sends microphone audio.
        pcm = struct.pack("<4h", 1, -1, 2, -2)
        await speaker.send_to(bytes_data=pcm)

        message = await worker.receive_from()
        (size,) = struct.unpack(">I", message[:4])
        header = json.loads(message[4:4 + size])
        self.assertEqual(message[4 + size:], pcm)
        self.assertEqual(header["listener"], self.b.id)
        self.assertEqual(header["speaker"], self.a.id)
        self.assertEqual(header["target"], "ru")
        self.assertIsNone(header["source"])
        self.assertEqual(header["call_id"], call_id)

        # The translator answers.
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

        # Turning it off stops the speaker's audio.
        await listener.send_json_to({
            "type": "translate", "call_id": call_id,
            "enabled": False, "language": "ru",
        })
        await listener.receive_json_from()
        self.assertFalse((await speaker.receive_json_from())["enabled"])
        await speaker.send_to(bytes_data=pcm)
        self.assertTrue(await worker.receive_nothing())

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()

        self.assertFalse(interpreter.worker_online())

    async def test_audio_after_the_call_is_not_forwarded(self):
        worker, _ = await self.connect_worker()
        speaker, listener, call_id = await self.start_call()

        await listener.send_json_to({
            "type": "translate", "call_id": call_id,
            "enabled": True, "language": "kk",
        })
        await listener.receive_json_from()
        await speaker.receive_json_from()

        await listener.send_json_to(
            {"type": "call_end", "call_id": call_id, "reason": "hangup"}
        )
        await speaker.receive_json_from()  # call_end

        await speaker.send_to(bytes_data=b"\x00\x01" * 100)
        self.assertTrue(await worker.receive_nothing())

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()

    async def test_cannot_translate_someone_elses_call(self):
        worker, _ = await self.connect_worker()
        speaker, listener, call_id = await self.start_call()

        await listener.send_json_to({
            "type": "translate", "call_id": call_id + 1,
            "enabled": True, "language": "ru",
        })
        self.assertTrue(await listener.receive_nothing())
        self.assertTrue(await speaker.receive_nothing())

        for communicator in (speaker, listener, worker):
            await communicator.disconnect()
