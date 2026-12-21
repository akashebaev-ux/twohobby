"""Admin for reports about users."""

from django.contrib import admin
from django.utils.html import format_html_join

from chat.models import ChatMessage

from .models import Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """Reports to review, newest first, open ones easy to filter."""

    list_display = (
        "created_on",
        "reported_username",
        "reason",
        "status",
        "reporter",
    )
    list_filter = ("status", "reason")
    search_fields = ("reported_username", "details")
    readonly_fields = (
        "created_on",
        "reporter",
        "reported_user",
        "reported_username",
        "reason",
        "details",
        "room",
        "post",
        "post_text",
        "conversation",
    )
    fields = readonly_fields + ("status", "staff_notes")

    @admin.display(description="Reported post")
    def post_text(self, obj):
        """The text of the reported community post, if any."""

        return obj.post.body if obj.post else "-"

    @admin.display(description="Conversation (last 50 messages)")
    def conversation(self, obj):
        """The end of the chat the report was made from, if any."""

        if not obj.room_id:
            return "-"

        messages = list(
            ChatMessage.objects.filter(room_id=obj.room_id)
            .select_related("sender")
            .order_by("-created_on")[:50]
        )
        messages.reverse()

        return format_html_join(
            "",
            "<p><small>{}</small> <strong>{}</strong>: {}{}</p>",
            (
                (
                    message.created_on.strftime("%Y-%m-%d %H:%M"),
                    message.sender.username,
                    message.message,
                    " [photo]" if message.image else "",
                )
                for message in messages
            ),
        ) or "-"
