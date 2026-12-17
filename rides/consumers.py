"""WebSocket consumer that pushes live ride map updates."""

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .live import (
    LIVE_MAP_GROUP,
    hidden_user_ids,
    user_group_name,
)


class LiveMapConsumer(AsyncJsonWebsocketConsumer):
    """
    Read-only stream of map events.

    All changes go through the HTTP views; this
    consumer only fans their events out, skipping
    events about users this person blocked or was
    blocked by.
    """

    async def connect(self):
        user = self.scope["user"]

        if user.is_anonymous:
            await self.close()
            return

        self.user_id = user.pk
        self.hidden_ids = await database_sync_to_async(
            hidden_user_ids
        )(user)
        self.groups_joined = [
            LIVE_MAP_GROUP,
            user_group_name(user.pk),
        ]

        for group in self.groups_joined:
            await self.channel_layer.group_add(
                group,
                self.channel_name,
            )

        await self.accept()

    async def disconnect(self, close_code):
        for group in getattr(self, "groups_joined", []):
            await self.channel_layer.group_discard(
                group,
                self.channel_name,
            )

    async def receive_json(self, content, **kwargs):
        # Clients only listen; updates go through
        # the authenticated HTTP endpoints.
        return

    async def live_event(self, event):
        if event.get("owner_id") in self.hidden_ids:
            return

        await self.send_json(event["payload"])
