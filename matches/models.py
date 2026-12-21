"""Database models for matching, posts, comments, and blocking users."""


from django.contrib.auth.models import User
from django.db import models
from django.utils.translation import gettext_lazy as _


class Swipe(models.Model):
    """
    Stores a swipe action between two
    :model:`auth.User` instances.
    """

    LIKE = "like"
    PASS = "pass"

    ACTION_CHOICES = [
        (LIKE, _("Like")),
        (PASS, _("Pass")),
    ]

    from_user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="swipes_made"
    )
    to_user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="swipes_received"
    )
    action = models.CharField(
        max_length=10,
        choices=ACTION_CHOICES
    )
    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Prevent duplicate swipes between users
        unique_together = ("from_user", "to_user")

    def __str__(self):
        """Return a readable representation of the swipe."""

        return f"{self.from_user} {self.action} {self.to_user}"


class LikePost(models.Model):
    """
    Stores a single post created by a
    :model:`auth.User`.
    """

    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="like_posts"
    )

    body = models.TextField(
        max_length=500
    )

    liked_by = models.ManyToManyField(
        User,
        related_name="liked_like_posts",
        blank=True
    )

    created_on = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        # Show newest posts first
        ordering = ["-created_on"]

    def __str__(self):
        """Return a readable representation of the post."""

        return f"{self.author} - {self.body[:30]}"


class LikeComment(models.Model):
    """
    Stores a single comment related to a
    :model:`matches.LikePost`.
    """

    post = models.ForeignKey(
        LikePost,
        on_delete=models.CASCADE,
        related_name="comments"
    )

    author = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    body = models.TextField(
        max_length=300
    )

    created_on = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        """Return a readable representation of the comment."""

        return f"{self.author} comment"


class BlockedUser(models.Model):
    """
    Stores a blocked relationship between two
    :model:`auth.User` instances.
    """

    blocker = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="blocked_users"
    )

    blocked = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="blocked_by_users"
    )

    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("blocker", "blocked")

    def __str__(self):
        """Return a readable representation of the blocked user."""

        return f"{self.blocker} blocked {self.blocked}"


class Report(models.Model):
    """
    A report about another user, made from their profile, a chat or a
    community post. Reviewed by staff in the admin.

    Reports survive either account being deleted (the user links become
    empty and the username is kept) so that deleting an account cannot
    erase the record of serious abuse. Reports older than a year are
    removed automatically, see :meth:`purge_old`.
    """

    REASON_CHOICES = [
        ("harassment", _("Harassment or threats")),
        ("scam", _("Scam, fraud or spam")),
        ("fake", _("Fake profile or impersonation")),
        ("inappropriate", _("Inappropriate photos or messages")),
        ("underage", _("Under 18")),
        ("ride_safety", _("Unsafe behaviour on a ride")),
        ("other", _("Something else")),
    ]

    STATUS_CHOICES = [
        ("open", _("Open")),
        ("actioned", _("Action taken")),
        ("dismissed", _("No action needed")),
    ]

    RETENTION_DAYS = 365

    reporter = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports_made",
    )

    reported_user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports_received",
    )

    reported_username = models.CharField(max_length=150)

    reason = models.CharField(max_length=20, choices=REASON_CHOICES)

    details = models.TextField(max_length=2000, blank=True)

    room = models.ForeignKey(
        "chat.ChatRoom",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    post = models.ForeignKey(
        LikePost,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="open",
    )

    staff_notes = models.TextField(blank=True)

    created_on = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_on"]

    def __str__(self):
        """Return a readable representation of the report."""

        return f"Report about {self.reported_username} ({self.reason})"

    @classmethod
    def purge_old(cls):
        """Delete reports older than the retention period."""

        from datetime import timedelta
        from django.utils import timezone

        cutoff = timezone.now() - timedelta(days=cls.RETENTION_DAYS)
        cls.objects.filter(created_on__lt=cutoff).delete()
