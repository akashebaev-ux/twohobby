"""Daily call allowance and call state changes."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Q
from django.utils import timezone

from .models import CallLog

# Each person can have this many calls per day, counting calls they
# make and calls they answer (a call counts once it is answered)...
DAILY_CALLS = 2
# ...and each call lasts at most this long.
CALL_SECONDS = 3 * 60

# The day starts at midnight Almaty time.
CALL_DAY_ZONE = ZoneInfo("Asia/Almaty")

# An unanswered call stops ringing after this long.
RING_SECONDS = 45


def day_start(now=None):
    local = timezone.localtime(now or timezone.now(), CALL_DAY_ZONE)
    return datetime.combine(local.date(), time.min, tzinfo=CALL_DAY_ZONE)


def calls_today(user, now=None):
    """Answered calls the user made or took today."""

    return CallLog.objects.filter(
        Q(caller=user) | Q(receiver=user),
        answered_at__gte=day_start(now),
    ).count()


def calls_left(user, now=None):
    return max(0, DAILY_CALLS - calls_today(user, now))


def end_call(call, now=None):
    """Mark a call as ended; returns False if it already was."""

    if call.ended_at is not None:
        return False

    call.ended_at = now or timezone.now()
    call.save(update_fields=["ended_at"])
    return True


def end_stale_calls(user, now=None):
    """
    Close calls the user is still listed in that can no longer be
    going on: unanswered past the ring time, or past their limit.
    """

    now = now or timezone.now()
    open_calls = CallLog.objects.filter(
        Q(caller=user) | Q(receiver=user),
        ended_at__isnull=True,
    )

    for call in open_calls:
        if call.answered_at is None:
            expired = now - call.started_at > timedelta(seconds=RING_SECONDS)
        else:
            expired = (
                now - call.answered_at
                >= timedelta(seconds=call.limit_seconds)
            )

        if expired:
            end_call(call, now)


def format_minutes(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}:{seconds:02d}"
