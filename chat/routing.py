"""WebSocket URL routing for the chat application."""


from django.urls import re_path

from . import consumers

websocket_urlpatterns = [
    re_path(
        r"ws/chat/(?P<room_id>\d+)/$",
        consumers.ChatConsumer.as_asgi(),
    ),
    re_path(
        r"ws/calls/$",
        consumers.CallConsumer.as_asgi(),
    ),
    re_path(
        r"ws/interpreter/$",
        consumers.InterpreterConsumer.as_asgi(),
    ),
]
