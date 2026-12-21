"""Views for the live ride map (instant bids and online drivers)."""

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST
from django.utils.translation import gettext as _

from .forms import (
    DriverDestinationForm,
    DriverLocationForm,
    DriverOnlineForm,
    LiveBidForm,
)
from .live import (
    DRIVER_STALE_AFTER,
    bid_cutoff,
    broadcast,
    estimate_minutes,
    expire_stale_bids,
    hidden_user_ids,
    online_drivers,
    open_live_bids,
    serialize_bid,
    serialize_public_driver,
    serialize_trip,
)
from . import roads
from .models import DriverPresence, Ride, RideRequest


MAX_BIDS_PER_PICK = 20

# Slightly wider than the map bounds so pins at the edge still route.
ALMATY_LAT = (43.0, 43.45)
ALMATY_LNG = (76.6, 77.25)


def form_errors(form):
    return {
        field: [str(error) for error in errors]
        for field, errors in form.errors.items()
    }


def error_response(message, status=400, errors=None):
    return JsonResponse(
        {
            "ok": False,
            "message": message,
            "errors": errors or {},
        },
        status=status,
    )


def tile_context():
    return {
        "ride_map_tile_url": settings.RIDE_MAP_TILE_URL,
        "ride_map_tile_attribution": (
            settings.RIDE_MAP_TILE_ATTRIBUTION
        ),
    }


def tracking_url(bid):
    return reverse(
        "rides:ride_tracking",
        kwargs={"pk": bid.pk},
    )


def active_live_ride(presence):
    ride = presence.live_ride

    if ride is not None and ride.status in (
        Ride.STATUS_PLANNED,
        Ride.STATUS_FULL,
    ):
        return ride

    return None


def latest_car(user):
    ride = (
        Ride.objects
        .filter(driver=user)
        .exclude(car_brand="")
        .order_by("-created_at")
        .first()
    )

    if ride is None:
        return "", ""

    return ride.car_brand, ride.car_model


def get_presence(user):
    presence, created = DriverPresence.objects.get_or_create(
        driver=user,
    )

    if created:
        presence.car_brand, presence.car_model = latest_car(user)
        presence.save(update_fields=["car_brand", "car_model"])

    return presence


def serialize_destination(presence):
    if presence.destination_latitude is None:
        return None

    return {
        "name": presence.destination_name,
        "lat": float(presence.destination_latitude),
        "lng": float(presence.destination_longitude),
    }


def broadcast_driver(presence):
    if (
        presence.is_online
        and presence.latitude is not None
        and presence.longitude is not None
    ):
        broadcast(
            {
                "type": "driver.update",
                "driver": serialize_public_driver(presence),
            },
            owner_id=presence.driver_id,
        )


# Pages


@login_required
def live_client(request):
    expire_stale_bids()

    active_bid = (
        RideRequest.objects
        .filter(
            passenger=request.user,
            is_instant=True,
            ride__isnull=True,
            status=RideRequest.STATUS_PENDING,
        )
        .select_related("passenger", "passenger__profile")
        .order_by("-created_at")
        .first()
    )

    current_trips = (
        RideRequest.objects
        .filter(
            passenger=request.user,
            is_instant=True,
            status=RideRequest.STATUS_ACCEPTED,
            ride__status__in=[
                Ride.STATUS_PLANNED,
                Ride.STATUS_FULL,
            ],
        )
        .select_related(
            "ride__driver",
            "ride__driver__profile",
        )
        .order_by("-created_at")
    )

    config = {
        "user_id": request.user.pk,
        "active_bid": (
            serialize_bid(active_bid) if active_bid else None
        ),
        "urls": {
            "state": reverse("rides:live_state"),
            "create_bid": reverse("rides:live_create_bid"),
            "cancel_bid": reverse(
                "rides:live_cancel_bid",
                kwargs={"pk": 0},
            ),
            "tracking": reverse(
                "rides:ride_tracking",
                kwargs={"pk": 0},
            ),
        },
    }

    return render(
        request,
        "rides/live_client.html",
        {
            "config": config,
            "current_trips": current_trips,
            **tile_context(),
        },
    )


@login_required
def live_driver(request):
    expire_stale_bids()

    presence = get_presence(request.user)
    ride = active_live_ride(presence)

    # Only reuse a saved position if it is recent; an old one
    # (from an earlier session) would put the car in the wrong
    # place until the next GPS fix.
    position_is_fresh = (
        presence.latitude is not None
        and presence.location_updated_at is not None
        and timezone.now() - presence.location_updated_at
        < DRIVER_STALE_AFTER
    )

    config = {
        "user_id": request.user.pk,
        "online": presence.is_online,
        "position": (
            {
                "lat": float(presence.latitude),
                "lng": float(presence.longitude),
            }
            if position_is_fresh
            else None
        ),
        "destination": serialize_destination(presence),
        "trip": serialize_trip(ride),
        "seats": presence.seats,
        "urls": {
            "state": reverse("rides:live_state"),
            "online": reverse("rides:live_driver_online"),
            "offline": reverse("rides:live_driver_offline"),
            "location": reverse("rides:live_driver_location"),
            "accept": reverse("rides:live_accept_bids"),
            "finish": reverse("rides:live_finish_trip"),
            "destination": reverse("rides:live_driver_destination"),
        },
    }

    return render(
        request,
        "rides/live_driver.html",
        {
            "config": config,
            "presence": presence,
            **tile_context(),
        },
    )


# Shared state


@login_required
@require_GET
def live_state(request):
    """Everything currently on the map, for page load and reconnects."""

    hidden = hidden_user_ids(request.user)

    bids = [
        serialize_bid(bid)
        for bid in open_live_bids()
        if bid.passenger_id not in hidden
    ]

    drivers = [
        serialize_public_driver(presence)
        for presence in online_drivers()
        if presence.driver_id not in hidden
        and presence.driver_id != request.user.pk
    ]

    return JsonResponse(
        {
            "ok": True,
            "bids": bids,
            "drivers": drivers,
        }
    )


# Client actions


@login_required
@require_POST
def create_live_bid(request):
    form = LiveBidForm(request.POST)

    if not form.is_valid():
        return error_response(
            _("Please check your ride details."),
            errors=form_errors(form),
        )

    data = form.cleaned_data

    with transaction.atomic():
        expire_stale_bids()

        has_open_bid = (
            RideRequest.objects
            .select_for_update()
            .filter(
                passenger=request.user,
                is_instant=True,
                ride__isnull=True,
                status=RideRequest.STATUS_PENDING,
            )
            .exists()
        )

        if has_open_bid:
            return error_response(
                (
                    _("You already have an open bid. "
                      "Cancel it to post a new one.")
                ),
                status=409,
            )

        now = timezone.localtime()

        bid = RideRequest.objects.create(
            passenger=request.user,
            ride=None,
            is_instant=True,
            pickup_point=data["pickup_name"],
            pickup_latitude=data["pickup_lat"],
            pickup_longitude=data["pickup_lng"],
            dropoff_point=data["dropoff_name"],
            dropoff_latitude=data["dropoff_lat"],
            dropoff_longitude=data["dropoff_lng"],
            seats_requested=data["seats_requested"],
            offered_price=data["offered_price"],
            message=data["message"],
            preferred_date=now.date(),
            preferred_time=now.time().replace(microsecond=0),
            status=RideRequest.STATUS_PENDING,
        )

        payload = serialize_bid(bid)

        transaction.on_commit(
            lambda: broadcast(
                {"type": "bid.new", "bid": payload},
                owner_id=request.user.pk,
            )
        )

    return JsonResponse(
        {"ok": True, "bid": payload},
        status=201,
    )


@login_required
@require_POST
def cancel_live_bid(request, pk):
    with transaction.atomic():
        bid = get_object_or_404(
            RideRequest.objects.select_for_update(),
            pk=pk,
            passenger=request.user,
            is_instant=True,
        )

        if (
            bid.status != RideRequest.STATUS_PENDING
            or bid.ride_id is not None
        ):
            return error_response(
                _("A driver has already picked this bid."),
                status=409,
            )

        bid.status = RideRequest.STATUS_CANCELLED
        bid.save(update_fields=["status"])

        transaction.on_commit(
            lambda: broadcast(
                {"type": "bid.removed", "bid_id": pk},
            )
        )

    return JsonResponse({"ok": True})


# Driver actions


@login_required
@require_POST
def driver_go_online(request):
    form = DriverOnlineForm(request.POST)

    if not form.is_valid():
        return error_response(
            _("Please check your car details."),
            errors=form_errors(form),
        )

    with transaction.atomic():
        presence = get_presence(request.user)
        presence = (
            DriverPresence.objects
            .select_for_update()
            .get(pk=presence.pk)
        )

        presence.is_online = True
        presence.seats = form.cleaned_data["seats"]
        presence.car_brand = form.cleaned_data["car_brand"]
        presence.car_model = form.cleaned_data["car_model"]
        presence.save()

        ride = active_live_ride(presence)

        if ride is not None:
            reserved = ride.available_seats - ride.remaining_seats

            if presence.seats >= reserved:
                ride.available_seats = presence.seats
                ride.status = (
                    Ride.STATUS_FULL
                    if presence.seats == reserved
                    else Ride.STATUS_PLANNED
                )
                ride.save(
                    update_fields=["available_seats", "status"]
                )

        transaction.on_commit(
            lambda: broadcast_driver(presence)
        )

    return JsonResponse(
        {
            "ok": True,
            "trip": serialize_trip(active_live_ride(presence)),
        }
    )


@login_required
@require_POST
def driver_go_offline(request):
    presence = get_presence(request.user)
    presence.is_online = False
    presence.save(update_fields=["is_online"])

    broadcast(
        {
            "type": "driver.offline",
            "driver_id": request.user.pk,
        },
        owner_id=request.user.pk,
    )

    return JsonResponse({"ok": True})


@login_required
@require_POST
def driver_location(request):
    form = DriverLocationForm(request.POST)

    if not form.is_valid():
        return error_response(
            _("Could not update your position."),
            errors=form_errors(form),
        )

    presence = get_presence(request.user)

    if not presence.is_online:
        return error_response(
            _("Go online to share your position."),
            status=409,
        )

    presence.latitude = form.cleaned_data["latitude"]
    presence.longitude = form.cleaned_data["longitude"]
    presence.heading = form.cleaned_data["heading"]
    presence.location_updated_at = timezone.now()
    presence.save(
        update_fields=[
            "latitude",
            "longitude",
            "heading",
            "location_updated_at",
        ]
    )

    broadcast_driver(presence)

    return JsonResponse({"ok": True})


@login_required
@require_POST
def driver_destination(request):
    """Set (pin or address) or clear where the driver is heading."""

    presence = get_presence(request.user)

    if request.POST.get("clear"):
        presence.destination_name = ""
        presence.destination_latitude = None
        presence.destination_longitude = None
    else:
        form = DriverDestinationForm(request.POST)

        if not form.is_valid():
            return error_response(
                _("Could not set your destination."),
                errors=form_errors(form),
            )

        presence.destination_name = form.cleaned_data["destination_name"]
        presence.destination_latitude = form.cleaned_data["destination_lat"]
        presence.destination_longitude = (
            form.cleaned_data["destination_lng"]
        )

    presence.save(
        update_fields=[
            "destination_name",
            "destination_latitude",
            "destination_longitude",
        ]
    )

    return JsonResponse(
        {"ok": True, "destination": serialize_destination(presence)}
    )


def parse_bid_ids(request):
    ids = []

    for value in request.POST.getlist("bid_ids"):
        try:
            ids.append(int(value))
        except (TypeError, ValueError):
            continue

    return list(dict.fromkeys(ids))


@login_required
@require_POST
def accept_live_bids(request):
    """
    Pick one or more client bids into the driver's
    live ride. Bids another driver took in the
    meantime are skipped; if the remaining bids need
    more seats than the car has free, nothing is
    accepted so the driver can choose again.
    """

    bid_ids = parse_bid_ids(request)

    if not bid_ids:
        return error_response(_("Select at least one client."))

    if len(bid_ids) > MAX_BIDS_PER_PICK:
        return error_response(
            _("You can pick up to %(count)s clients at once.")
            % {"count": MAX_BIDS_PER_PICK}
        )

    hidden = hidden_user_ids(request.user)

    with transaction.atomic():
        presence = (
            DriverPresence.objects
            .select_for_update(of=("self",))
            .select_related("live_ride")
            .filter(driver=request.user)
            .first()
        )

        if presence is None or not presence.is_online:
            return error_response(
                _("Go online before picking clients."),
                status=409,
            )

        bids = list(
            RideRequest.objects
            # Lock only the bid rows: the profile join is
            # nullable and Postgres refuses to lock it.
            .select_for_update(of=("self",))
            .filter(
                pk__in=bid_ids,
                is_instant=True,
                ride__isnull=True,
                status=RideRequest.STATUS_PENDING,
                created_at__gte=bid_cutoff(),
            )
            .exclude(passenger=request.user)
            .exclude(passenger_id__in=hidden)
            .select_related("passenger", "passenger__profile")
            .order_by("created_at")
        )

        if not bids:
            return error_response(
                _("These clients were already picked by other drivers."),
                status=409,
            )

        ride = active_live_ride(presence)

        if ride is not None:
            ride = Ride.objects.select_for_update().get(pk=ride.pk)

        seats_needed = sum(bid.seats_requested for bid in bids)
        seats_free = (
            ride.remaining_seats
            if ride is not None
            else presence.seats
        )

        if seats_needed > seats_free:
            return error_response(
                _(
                    "These clients need %(needed)s seats "
                    "but you have %(free)s free."
                ) % {"needed": seats_needed, "free": seats_free},
                status=409,
            )

        if ride is None:
            first = bids[0]
            ride = Ride.objects.create(
                driver=request.user,
                is_live=True,
                start_name=first.pickup_point,
                start_latitude=first.pickup_latitude,
                start_longitude=first.pickup_longitude,
                destination_name=first.dropoff_point,
                destination_latitude=first.dropoff_latitude,
                destination_longitude=first.dropoff_longitude,
                departure_time=timezone.now(),
                available_seats=presence.seats,
                car_brand=presence.car_brand,
                car_model=presence.car_model,
                description="Live trip from the ride map.",
            )
            presence.live_ride = ride
            presence.save(update_fields=["live_ride"])

        accepted_ids = [bid.pk for bid in bids]

        RideRequest.objects.filter(pk__in=accepted_ids).update(
            ride=ride,
            status=RideRequest.STATUS_ACCEPTED,
        )

        if ride.remaining_seats == 0:
            ride.status = Ride.STATUS_FULL
            ride.save(update_fields=["status"])

        driver_name = request.user.username
        profile = getattr(request.user, "profile", None)

        if profile is not None and profile.display_name:
            driver_name = profile.display_name

        car = presence.car_label
        notifications = [
            (bid.pk, bid.passenger_id, tracking_url(bid))
            for bid in bids
        ]

        def notify():
            for bid_id, passenger_id, url in notifications:
                broadcast({"type": "bid.removed", "bid_id": bid_id})
                broadcast(
                    {
                        "type": "bid.accepted",
                        "bid_id": bid_id,
                        "driver_name": driver_name,
                        "car": car,
                        "tracking_url": url,
                    },
                    user_id=passenger_id,
                )
            broadcast_driver(presence)

        transaction.on_commit(notify)

    unavailable = [pk for pk in bid_ids if pk not in accepted_ids]

    return JsonResponse(
        {
            "ok": True,
            "accepted": accepted_ids,
            "unavailable": unavailable,
            "trip": serialize_trip(ride),
        }
    )


@login_required
@require_POST
def finish_live_trip(request):
    with transaction.atomic():
        presence = (
            DriverPresence.objects
            .select_for_update()
            .filter(driver=request.user)
            .first()
        )

        if presence is None or active_live_ride(presence) is None:
            return error_response(
                _("You have no live trip in progress."),
                status=409,
            )

        ride = presence.live_ride
        ride.status = Ride.STATUS_COMPLETED
        ride.save(update_fields=["status"])

        presence.live_ride = None
        presence.save(update_fields=["live_ride"])

        transaction.on_commit(lambda: broadcast_driver(presence))

    return JsonResponse({"ok": True, "trip": None})


# Driving routes


MAX_ROUTE_POINTS = 12


@login_required
@require_GET
def road_route(request):
    """
    Fastest driving route through points given as
    ?points=lat,lng;lat,lng;... using our own Almaty router.
    """

    points = []

    for pair in request.GET.get("points", "").split(";"):
        try:
            lat, lng = (float(value) for value in pair.split(","))
        except ValueError:
            return error_response(_("Invalid route points."))

        if not (
            ALMATY_LAT[0] <= lat <= ALMATY_LAT[1]
            and ALMATY_LNG[0] <= lng <= ALMATY_LNG[1]
        ):
            return error_response(_("Route points must be in Almaty."))

        points.append((lat, lng))

    if not 2 <= len(points) <= MAX_ROUTE_POINTS:
        return error_response(
            f"Give between 2 and {MAX_ROUTE_POINTS} points."
        )

    result = roads.route(points)

    if result is None:
        return error_response(_("Routing is not available."), status=503)

    response = JsonResponse({"ok": True, **result})
    response["Cache-Control"] = "private, max-age=300"
    return response


# Passenger tracking


@login_required
@require_GET
def tracking_driver_location(request, pk):
    """Exact car position, only for a passenger the driver accepted."""

    ride_request = get_object_or_404(
        RideRequest.objects.select_related("ride"),
        pk=pk,
        passenger=request.user,
        status=RideRequest.STATUS_ACCEPTED,
        ride__isnull=False,
    )

    ride = ride_request.ride

    if ride.status not in (Ride.STATUS_PLANNED, Ride.STATUS_FULL):
        return JsonResponse(
            {"ok": True, "online": False, "trip_status": ride.status}
        )

    presence = (
        online_drivers()
        .filter(driver_id=ride.driver_id)
        .first()
    )

    if presence is None:
        return JsonResponse(
            {"ok": True, "online": False, "trip_status": ride.status}
        )

    eta = None

    if ride_request.pickup_latitude is not None:
        eta = estimate_minutes(
            presence.latitude,
            presence.longitude,
            ride_request.pickup_latitude,
            ride_request.pickup_longitude,
        )

    return JsonResponse(
        {
            "ok": True,
            "online": True,
            "trip_status": ride.status,
            "lat": float(presence.latitude),
            "lng": float(presence.longitude),
            "heading": presence.heading,
            "eta_minutes": eta,
        }
    )
