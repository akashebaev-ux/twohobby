"""
Live ride map: helpers shared by the live views
and the WebSocket consumer.

Clients post instant bids with exact pickup and
drop-off pins. Online drivers stream their car
position, see every open bid on the map and can
pick several bids at once into one live ride.
"""

import logging
import math
from datetime import timedelta
from decimal import Decimal

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from matches.models import BlockedUser

from .models import DriverPresence, RideRequest


logger = logging.getLogger(__name__)

LIVE_MAP_GROUP = "rides_live_map"

# Bids older than this disappear from the map.
BID_TTL = timedelta(minutes=30)

# Cars that have not reported a position for this
# long are treated as offline.
DRIVER_STALE_AFTER = timedelta(minutes=2)

# Public car positions are rounded to roughly
# 100 metres; only an accepted passenger sees the
# exact position on the tracking page.
PUBLIC_POSITION_DECIMALS = 3

AVERAGE_CITY_SPEED_KMH = 25
ROAD_DISTANCE_FACTOR = 1.3


def user_group_name(user_id):
    return f"rides_live_user_{user_id}"


def hidden_user_ids(user):
    """
    Users that must not see each other on the
    live map because one blocked the other.
    """

    pairs = BlockedUser.objects.filter(
        Q(blocker=user) | Q(blocked=user)
    ).values_list("blocker_id", "blocked_id")

    hidden = set()

    for blocker_id, blocked_id in pairs:
        hidden.add(blocker_id)
        hidden.add(blocked_id)

    hidden.discard(user.pk)

    return hidden


def bid_cutoff():
    return timezone.now() - BID_TTL


def expire_stale_bids():
    """Cancel instant bids nobody picked in time."""

    return RideRequest.objects.filter(
        is_instant=True,
        ride__isnull=True,
        status=RideRequest.STATUS_PENDING,
        created_at__lt=bid_cutoff(),
    ).update(
        status=RideRequest.STATUS_CANCELLED,
    )


def open_live_bids():
    return (
        RideRequest.objects
        .filter(
            is_instant=True,
            ride__isnull=True,
            status=RideRequest.STATUS_PENDING,
            created_at__gte=bid_cutoff(),
            pickup_latitude__isnull=False,
            pickup_longitude__isnull=False,
        )
        .select_related(
            "passenger",
            "passenger__profile",
        )
        .order_by("created_at")
    )


def online_drivers():
    return (
        DriverPresence.objects
        .filter(
            is_online=True,
            latitude__isnull=False,
            longitude__isnull=False,
            location_updated_at__gte=(
                timezone.now() - DRIVER_STALE_AFTER
            ),
        )
        .select_related("driver", "live_ride")
    )


def display_name(user):
    profile = getattr(user, "profile", None)

    if profile is not None and profile.display_name:
        return profile.display_name

    return user.username


def avatar_url(user):
    profile = getattr(user, "profile", None)

    if profile is None or not profile.profile_image:
        return ""

    try:
        return profile.profile_image.url
    except Exception:  # pragma: no cover - storage dependent
        return ""


def _float(value):
    return float(value) if value is not None else None


def serialize_bid(bid):
    return {
        "id": bid.pk,
        "passenger_id": bid.passenger_id,
        "passenger_name": display_name(bid.passenger),
        "avatar_url": avatar_url(bid.passenger),
        "pickup": {
            "name": bid.pickup_point,
            "lat": _float(bid.pickup_latitude),
            "lng": _float(bid.pickup_longitude),
        },
        "dropoff": {
            "name": bid.dropoff_point,
            "lat": _float(bid.dropoff_latitude),
            "lng": _float(bid.dropoff_longitude),
        },
        "seats": bid.seats_requested,
        "price": str(
            Decimal(bid.offered_price).quantize(Decimal("0.01"))
        ),
        "message": bid.message,
        "created_at": bid.created_at.isoformat(),
        "chat_url": reverse(
            "start_chat",
            kwargs={"user_id": bid.passenger_id},
        ),
    }


def free_seats(presence):
    ride = presence.live_ride

    if ride is not None and ride.status in (
        ride.STATUS_PLANNED,
        ride.STATUS_FULL,
    ):
        return ride.remaining_seats

    return presence.seats


def serialize_public_driver(presence):
    """Car marker data that every map user may see."""

    return {
        "driver_id": presence.driver_id,
        "lat": round(
            float(presence.latitude),
            PUBLIC_POSITION_DECIMALS,
        ),
        "lng": round(
            float(presence.longitude),
            PUBLIC_POSITION_DECIMALS,
        ),
        "heading": presence.heading,
        "car": presence.car_label,
        "free_seats": free_seats(presence),
        "updated_at": (
            presence.location_updated_at.isoformat()
            if presence.location_updated_at
            else None
        ),
    }


def serialize_trip(ride):
    """The driver's own view of a live ride."""

    if ride is None:
        return None

    passengers = (
        ride.requests
        .filter(status=RideRequest.STATUS_ACCEPTED)
        .select_related(
            "passenger",
            "passenger__profile",
        )
        .order_by("created_at")
    )

    return {
        "id": ride.pk,
        "status": ride.status,
        "seats": ride.available_seats,
        "free_seats": ride.remaining_seats,
        "detail_url": reverse(
            "rides:ride_detail",
            kwargs={"pk": ride.pk},
        ),
        "passengers": [
            serialize_bid(bid)
            for bid in passengers
        ],
    }


def distance_km(lat_a, lng_a, lat_b, lng_b):
    """Great-circle distance between two points."""

    lat_a, lng_a, lat_b, lng_b = map(
        math.radians,
        (
            float(lat_a),
            float(lng_a),
            float(lat_b),
            float(lng_b),
        ),
    )

    a = (
        math.sin((lat_b - lat_a) / 2) ** 2
        + math.cos(lat_a)
        * math.cos(lat_b)
        * math.sin((lng_b - lng_a) / 2) ** 2
    )

    return 6371 * 2 * math.asin(math.sqrt(a))


def estimate_minutes(lat_a, lng_a, lat_b, lng_b):
    road_km = (
        distance_km(lat_a, lng_a, lat_b, lng_b)
        * ROAD_DISTANCE_FACTOR
    )

    return max(
        1,
        round(road_km / AVERAGE_CITY_SPEED_KMH * 60),
    )


def broadcast(payload, owner_id=None, user_id=None):
    """
    Push an event to every live map, or to one user.

    owner_id is the user the event is about, so each
    consumer can drop it if that user is blocked.
    Failures are logged and never break the request
    that triggered them.
    """

    channel_layer = get_channel_layer()

    if channel_layer is None:
        return

    group = (
        user_group_name(user_id)
        if user_id is not None
        else LIVE_MAP_GROUP
    )

    try:
        async_to_sync(channel_layer.group_send)(
            group,
            {
                "type": "live.event",
                "owner_id": owner_id,
                "payload": payload,
            },
        )
    except Exception:  # pragma: no cover - layer outage
        logger.exception(
            "Could not broadcast live ride event."
        )
