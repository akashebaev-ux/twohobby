"""WebSocket consumer handling chat, images, and WebRTC calls."""


import json
import logging

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.db import transaction
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from . import calls
from .models import CallLog, ChatMessage, ChatRoom

# Why calls end, for diagnosing call problems in the logs.
call_log = logging.getLogger("twohobby.calls")

SIGNAL_TYPES = ("webrtc_offer", "webrtc_answer", "ice_candidate")


def scope_language(scope):
    """The visitor's chosen language (cookie) or their browser's."""

    cookies = scope.get("cookies") or {}
    chosen = cookies.get(settings.LANGUAGE_COOKIE_NAME)
    supported = dict(settings.LANGUAGES)

    if chosen in supported:
        return chosen

    headers = dict(scope.get("headers") or [])
    accept = headers.get(b"accept-language", b"").decode("latin-1")

    for part in accept.split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in supported:
            return code

    return settings.LANGUAGE_CODE[:2]


class ChatConsumer(AsyncWebsocketConsumer):
    """Consumer for real-time chat and call functionality."""

    async def connect(self):
        """Connect a user to the chat room WebSocket."""

        self.room_id = self.scope["url_route"]["kwargs"]["room_id"]
        self.room_group_name = f"chat_{self.room_id}"
        # The call this browser tab placed or answered, if any.
        self.call_id = None

        user = self.scope["user"]

        if user.is_anonymous:
            await self.close()
            return

        has_access = await self.user_has_access(user, self.room_id)

        if not has_access:
            await self.close()
            return

        await self.channel_layer.group_add(
            self.room_group_name,
            self.channel_name
        )

        await self.accept()

    async def disconnect(self, close_code):
        """Disconnect a user from the chat room."""

        # Closing the page that holds a call hangs it up.
        if getattr(self, "call_id", None):
            await self.finish_call(self.call_id, "hangup")

        if hasattr(self, "room_group_name"):
            await self.channel_layer.group_discard(
                self.room_group_name,
                self.channel_name
            )

    async def receive(self, text_data):
        """Receive and process WebSocket messages."""

        data = json.loads(text_data)
        kind = data.get("type")

        if kind == "call_invite":
            await self.place_call()
            return

        if kind == "call_accept":
            await self.answer_call(data.get("call_id"))
            return

        if kind == "mic_error":
            call_log.info(
                "microphone failed for user %s in room %s: %s (%s)",
                self.scope["user"].id,
                self.room_id,
                str(data.get("detail", ""))[:60],
                dict(self.scope.get("headers", [])).get(
                    b"user-agent", b""
                ).decode("latin-1")[:160],
            )
            return

        if kind == "call_end":
            await self.finish_call(
                data.get("call_id"),
                data.get("reason") or "hangup",
            )
            return

        if kind in SIGNAL_TYPES:
            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    "type": "webrtc_signal",
                    "data": data,
                    "username": self.scope["user"].username,
                }
            )
            return

        message = data.get("message", "")
        username = self.scope["user"].username
        is_voice = data.get("is_voice", False)

        if not is_voice:
            await self.save_message(message)

            await self.channel_layer.group_send(
                self.room_group_name,
                {
                    "type": "chat_message",
                    "message": message,
                    "username": username,
                }
            )

    # Calls

    async def send_json(self, payload):
        await self.send(text_data=json.dumps(payload))

    async def place_call(self):
        result = await self.create_call()

        if "error" in result:
            await self.send_json({
                "type": "call_limit",
                "message": result["error"],
            })
            return

        self.call_id = result["call_id"]

        await self.send_json({
            "type": "call_ringing",
            "call_id": self.call_id,
            "ring_seconds": calls.RING_SECONDS,
        })

        await self.channel_layer.group_send(
            f"user_{result['receiver_id']}",
            {
                "type": "incoming_call",
                "username": self.scope["user"].username,
                "room_id": self.room_id,
                "call_id": self.call_id,
            }
        )

    async def answer_call(self, call_id):
        result = await self.mark_answered(call_id)

        if "error" in result:
            await self.send_json({
                "type": "call_end",
                "call_id": call_id,
                "reason": result["error"],
                "username": "",
            })
            return

        self.call_id = result["call_id"]

        # Stop the ringing popup on the answerer's other pages.
        await self.channel_layer.group_send(
            f"user_{self.scope['user'].id}",
            {"type": "call_cancelled", "call_id": self.call_id},
        )

        await self.channel_layer.group_send(
            self.room_group_name,
            {
                "type": "call_accept",
                "username": self.scope["user"].username,
                "call_id": self.call_id,
                "limit_seconds": result["limit_seconds"],
            }
        )

    async def finish_call(self, call_id, reason):
        ended = await self.mark_ended(call_id)

        if call_id and call_id == self.call_id:
            self.call_id = None

        if not ended:
            return

        call_log.info(
            "call %s ended by user %s: %s",
            ended["call_id"], self.scope["user"].id, reason,
        )

        event = {
            "type": "call_end",
            "username": self.scope["user"].username,
            "call_id": ended["call_id"],
            "reason": reason,
        }

        await self.channel_layer.group_send(self.room_group_name, event)

        # Stop the ringing popup on the other person's pages.
        await self.channel_layer.group_send(
            f"user_{ended['other_id']}",
            {**event, "type": "call_cancelled"},
        )

    @sync_to_async
    def create_call(self):
        with translation.override(scope_language(self.scope)):
            return self._create_call()

    def _create_call(self):
        user = self.scope["user"]
        room = ChatRoom.objects.get(id=self.room_id)
        receiver = room.users.exclude(id=user.id).first()

        if receiver is None:
            return {"error": _("There is nobody to call in this chat.")}

        now = timezone.now()
        calls.end_stale_calls(user, now)
        calls.end_stale_calls(receiver, now)

        if calls.remaining_seconds(user, now) <= 0:
            return {
                "error": _(
                    "You have used your 5 minutes of calls for today. "
                    "Calls are available again after midnight."
                )
            }

        if calls.remaining_seconds(receiver, now) <= 0:
            return {
                "error": _(
                    "%(name)s has no call time left today."
                ) % {"name": receiver.username}
            }

        busy = CallLog.objects.filter(
            receiver=receiver, ended_at__isnull=True
        ).exists() or CallLog.objects.filter(
            caller=receiver, ended_at__isnull=True
        ).exists()

        if busy:
            return {
                "error": _("%(name)s is on another call.")
                % {"name": receiver.username}
            }

        call = CallLog.objects.create(
            room=room,
            caller=user,
            receiver=receiver,
        )

        return {"call_id": call.id, "receiver_id": receiver.id}

    @sync_to_async
    def mark_answered(self, call_id):
        user = self.scope["user"]
        now = timezone.now()

        try:
            call_id = int(call_id)
        except (TypeError, ValueError):
            return {"error": "missed"}

        with transaction.atomic():
            call = (
                CallLog.objects.select_for_update()
                .filter(
                    id=call_id,
                    room_id=self.room_id,
                    receiver=user,
                )
                .first()
            )

            if (
                call is None
                or call.ended_at is not None
                or call.answered_at is not None
                or (now - call.started_at).total_seconds()
                > calls.RING_SECONDS
            ):
                return {"error": "missed"}

            limit = min(
                calls.remaining_seconds(call.caller, now),
                calls.remaining_seconds(user, now),
            )

            if limit <= 0:
                calls.end_call(call, now)
                return {"error": "time_limit"}

            call.answered_at = now
            call.limit_seconds = limit
            call.save(update_fields=["answered_at", "limit_seconds"])

        return {"call_id": call.id, "limit_seconds": limit}

    @sync_to_async
    def mark_ended(self, call_id):
        user = self.scope["user"]

        try:
            call = CallLog.objects.get(
                id=int(call_id),
                room_id=self.room_id,
            )
        except (CallLog.DoesNotExist, TypeError, ValueError):
            return None

        if user.id not in (call.caller_id, call.receiver_id):
            return None

        if not calls.end_call(call):
            return None

        other_id = (
            call.receiver_id if user.id == call.caller_id
            else call.caller_id
        )
        return {"call_id": call.id, "other_id": other_id}

    # Events from the room group

    async def chat_message(self, event):
        """Send chat messages to the WebSocket."""

        await self.send_json({
            "type": "chat_message",
            "message": event["message"],
            "username": event["username"],
        })

    async def call_accept(self, event):
        """Send call acceptance event to chat participants."""

        await self.send_json({
            "type": "call_accept",
            "username": event["username"],
            "call_id": event["call_id"],
            "limit_seconds": event["limit_seconds"],
        })

    async def call_end(self, event):
        """Tell both sides a call is over."""

        if event["call_id"] == self.call_id:
            self.call_id = None

        await self.send_json({
            "type": "call_end",
            "username": event["username"],
            "call_id": event["call_id"],
            "reason": event["reason"],
        })

    async def webrtc_signal(self, event):
        """Handle WebRTC signaling events."""

        data = event["data"]
        data["username"] = event["username"]

        await self.send_json(data)

    @sync_to_async
    def user_has_access(self, user, room_id):
        """Check whether the user has access to the chat room."""

        return ChatRoom.objects.filter(
            id=room_id,
            users=user
        ).exists()

    @sync_to_async
    def save_message(self, message):
        """Save a chat message to the database."""

        room = ChatRoom.objects.get(id=self.room_id)

        ChatMessage.objects.create(
            room=room,
            sender=self.scope["user"],
            message=message
        )

    async def chat_image(self, event):
        """Send image messages to connected users."""

        await self.send_json({
            "type": "image",
            "username": event["username"],
            "image_url": event["image_url"],
        })


class CallConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        """Connect user to personal incoming-call WebSocket group."""
        user = self.scope["user"]

        if user.is_anonymous:
            await self.close()
            return

        self.user_group_name = f"user_{user.id}"

        await self.channel_layer.group_add(
            self.user_group_name,
            self.channel_name
        )

        await self.accept()

    async def disconnect(self, close_code):
        """Remove user from personal call notification group."""

        if hasattr(self, "user_group_name"):
            await self.channel_layer.group_discard(
                self.user_group_name,
                self.channel_name
            )

    async def receive(self, text_data):
        """Declining from the incoming-call popup on any page."""

        data = json.loads(text_data)

        if data.get("type") != "call_decline":
            return

        declined = await self.decline(data.get("call_id"))

        if not declined:
            return

        call_log.info(
            "call %s declined from popup by user %s",
            declined["call_id"], self.scope["user"].id,
        )

        event = {
            "type": "call_end",
            "username": self.scope["user"].username,
            "call_id": declined["call_id"],
            "reason": "declined",
        }

        await self.channel_layer.group_send(
            f"chat_{declined['room_id']}", event
        )
        await self.channel_layer.group_send(
            self.user_group_name, {**event, "type": "call_cancelled"}
        )

    @sync_to_async
    def decline(self, call_id):
        try:
            call = CallLog.objects.get(
                id=int(call_id),
                receiver=self.scope["user"],
                answered_at__isnull=True,
            )
        except (CallLog.DoesNotExist, TypeError, ValueError):
            return None

        if not calls.end_call(call):
            return None

        return {"call_id": call.id, "room_id": call.room_id}

    async def incoming_call(self, event):
        """Send incoming call notification to the receiver."""
        await self.send(text_data=json.dumps({
            "type": "incoming_call",
            "username": event["username"],
            "room_id": event["room_id"],
            "call_id": event["call_id"],
        }))

    async def call_cancelled(self, event):
        """The call stopped ringing (cancelled, declined or answered)."""
        await self.send(text_data=json.dumps({
            "type": "call_cancelled",
            "call_id": event["call_id"],
        }))
