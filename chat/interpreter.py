"""
Live call translation.

The translating is done by our own computer (the "worker", see
speech/worker.py), which connects to /ws/interpreter/ with a secret
token. During a call, when one person turns translation on, the other
person's browser sends its microphone audio here; we pass it to the
worker and send the text, translation and spoken translation back to
the listener (and the text to the speaker as subtitles).

Nothing is stored: audio and text only pass through.
"""

import hmac
import time

from django.conf import settings

WORKERS_GROUP = "interpreter_workers"

LANGUAGES = ("en", "ru", "kk", "sv")

# 16 kHz 16-bit mono; a browser sends about a quarter second at a time.
MAX_CHUNK_BYTES = 64 * 1024

# The worker says hello at least this often.
WORKER_TIMEOUT_SECONDS = 60

# Kept in memory: the site runs as one process. With several
# processes this would need to live in Redis.
_state = {"last_seen": 0.0, "connected": 0}


def token_is_valid(token):
    """Whether ``token`` is the worker's secret token."""

    expected = settings.INTERPRETER_TOKEN

    if not expected or not token:
        return False

    return hmac.compare_digest(str(token), str(expected))


def worker_connected():
    _state["connected"] += 1
    worker_alive()


def worker_disconnected():
    _state["connected"] = max(0, _state["connected"] - 1)


def worker_alive():
    _state["last_seen"] = time.monotonic()


def worker_online():
    """Whether a translator is connected and recently heard from."""

    return (
        _state["connected"] > 0
        and time.monotonic() - _state["last_seen"] < WORKER_TIMEOUT_SECONDS
    )


def language_or_none(value):
    """A supported language code, or None."""

    return value if value in LANGUAGES else None
