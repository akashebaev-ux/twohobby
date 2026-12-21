"""Database models for chat, messaging, and call functionality."""

from cloudinary.models import CloudinaryField
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class ChatRoom(models.Model):
    """
    Stores a private chat room related to multiple
    :model:`auth.User` instances.
    """

    users = models.ManyToManyField(
        User,
        related_name="chat_rooms"
    )
    created_on = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        """Return a readable representation of the chat room."""

        return f"ChatRoom {self.id}"


class ChatMessage(models.Model):
    """
    Stores a single chat message related to a
    :model:`chat.ChatRoom` and :model:`auth.User`.
    """

    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="messages"
    )
    sender = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="sent_messages"
    )
    message = models.TextField(blank=True)

    image = CloudinaryField(
        "image",
        blank=True,
        null=True
    )

    created_on = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_on"]

    def __str__(self):
        """Return a readable representation of the chat message."""

        return f"{self.sender.username}: {self.message[:20]}"


class CallLog(models.Model):
    """
    Stores a call activity entry between two
    :model:`auth.User` instances.
    """

    caller = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="calls_made"
    )

    receiver = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="calls_received"
    )

    room = models.ForeignKey(
        ChatRoom,
        on_delete=models.CASCADE,
        related_name="calls",
        null=True,
        blank=True,
    )

    # When the call was placed, answered and ended.
    started_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    # Longest the call may last, from the daily allowance left
    # when it was answered.
    limit_seconds = models.PositiveIntegerField(default=0)

    def __str__(self):
        """Return a readable representation of the call log."""

        return f"{self.caller} called {self.receiver}"

    @property
    def is_active(self):
        return self.ended_at is None

    def talk_seconds(self, now=None):
        """Seconds of conversation, never more than the limit."""

        if self.answered_at is None:
            return 0

        end = self.ended_at or now or timezone.now()
        seconds = max(0, int((end - self.answered_at).total_seconds()))
        return min(seconds, self.limit_seconds)
