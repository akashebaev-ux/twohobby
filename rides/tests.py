from datetime import timedelta
from decimal import Decimal
from unittest import mock

from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from matches.models import BlockedUser

from .consumers import LiveMapConsumer
from .forms import RideForm
from .geocoding import GeocodingError, GeocodingUnavailable
from .live import LIVE_MAP_GROUP
from .models import DriverPresence, Ride, RideRequest


# Points inside Almaty.
ABAY = ("43.238900", "76.945600")
DOSTYK = ("43.233000", "76.957000")
MEGA = ("43.201800", "76.892400")
AIRPORT = ("43.352100", "77.040500")


def make_user(username):
    return User.objects.create_user(
        username=username,
        password="testpassword123",
    )


def bid_payload(pickup=ABAY, dropoff=DOSTYK, **extra):
    data = {
        "pickup_name": "Abay Avenue",
        "pickup_lat": pickup[0],
        "pickup_lng": pickup[1],
        "dropoff_name": "Dostyk Plaza",
        "dropoff_lat": dropoff[0],
        "dropoff_lng": dropoff[1],
        "seats_requested": 1,
        "offered_price": "1500",
        "message": "",
    }
    data.update(extra)
    return data


def make_bid(passenger, seats=1, created_at=None, **extra):
    bid = RideRequest.objects.create(
        passenger=passenger,
        is_instant=True,
        pickup_point="Abay Avenue",
        pickup_latitude=Decimal(ABAY[0]),
        pickup_longitude=Decimal(ABAY[1]),
        dropoff_point="Dostyk Plaza",
        dropoff_latitude=Decimal(DOSTYK[0]),
        dropoff_longitude=Decimal(DOSTYK[1]),
        seats_requested=seats,
        offered_price=Decimal("1500"),
        **extra,
    )

    if created_at is not None:
        RideRequest.objects.filter(pk=bid.pk).update(
            created_at=created_at,
        )
        bid.refresh_from_db()

    return bid


def make_online_driver(user, seats=4, position=MEGA):
    return DriverPresence.objects.create(
        driver=user,
        is_online=True,
        seats=seats,
        car_brand="Toyota",
        car_model="Camry",
        latitude=Decimal(position[0]),
        longitude=Decimal(position[1]),
        location_updated_at=timezone.now(),
    )


class LiveBidTests(TestCase):
    def setUp(self):
        self.client_user = make_user("client")
        self.client.force_login(self.client_user)

    def test_client_can_post_bid_with_map_pins(self):
        response = self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(),
        )

        self.assertEqual(response.status_code, 201)

        bid = RideRequest.objects.get()
        self.assertTrue(bid.is_instant)
        self.assertIsNone(bid.ride)
        self.assertEqual(bid.status, RideRequest.STATUS_PENDING)
        self.assertEqual(bid.pickup_latitude, Decimal(ABAY[0]))
        self.assertEqual(bid.dropoff_longitude, Decimal(DOSTYK[1]))
        self.assertEqual(response.json()["bid"]["price"], "1500.00")

    @mock.patch(
        "rides.forms.reverse_geocode",
        return_value="Abay Ave 10",
    )
    def test_pin_without_name_gets_an_address(self, reverse_geocode):
        self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(pickup_name=""),
        )

        self.assertEqual(
            RideRequest.objects.get().pickup_point,
            "Abay Ave 10",
        )

    @mock.patch(
        "rides.forms.geocode_location",
        return_value=(Decimal("43.250000"), Decimal("76.900000")),
    )
    def test_typed_address_is_geocoded(self, geocode):
        self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(dropoff_lat="", dropoff_lng=""),
        )

        geocode.assert_called_once_with("Dostyk Plaza")
        self.assertEqual(
            RideRequest.objects.get().dropoff_latitude,
            Decimal("43.250000"),
        )

    def test_pins_outside_almaty_are_rejected(self):
        response = self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(pickup=("51.169400", "71.449100")),
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("pickup_name", response.json()["errors"])
        self.assertFalse(RideRequest.objects.exists())

    def test_pickup_and_destination_must_differ(self):
        response = self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(dropoff=ABAY),
        )

        self.assertEqual(response.status_code, 400)

    def test_only_one_open_bid_per_client(self):
        make_bid(self.client_user)

        response = self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(),
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(RideRequest.objects.count(), 1)

    def test_expired_bid_does_not_block_a_new_one(self):
        old = make_bid(
            self.client_user,
            created_at=timezone.now() - timedelta(hours=1),
        )

        response = self.client.post(
            reverse("rides:live_create_bid"),
            bid_payload(),
        )

        self.assertEqual(response.status_code, 201)
        old.refresh_from_db()
        self.assertEqual(old.status, RideRequest.STATUS_CANCELLED)

    def test_client_can_cancel_own_bid(self):
        bid = make_bid(self.client_user)

        response = self.client.post(
            reverse("rides:live_cancel_bid", kwargs={"pk": bid.pk}),
        )

        self.assertEqual(response.status_code, 200)
        bid.refresh_from_db()
        self.assertEqual(bid.status, RideRequest.STATUS_CANCELLED)

    def test_client_cannot_cancel_someone_elses_bid(self):
        bid = make_bid(make_user("other"))

        response = self.client.post(
            reverse("rides:live_cancel_bid", kwargs={"pk": bid.pk}),
        )

        self.assertEqual(response.status_code, 404)

    def test_live_pages_require_login(self):
        self.client.logout()

        for name in ("rides:live_client", "rides:live_driver"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 302)

    def test_live_pages_render(self):
        for name in ("rides:live_client", "rides:live_driver"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'id="live-map"')


class LiveStateTests(TestCase):
    def setUp(self):
        self.driver = make_user("driver")
        self.client.force_login(self.driver)

    def test_state_lists_open_bids_and_online_cars(self):
        bid = make_bid(make_user("client"))
        make_online_driver(make_user("other_driver"))

        data = self.client.get(reverse("rides:live_state")).json()

        self.assertEqual([b["id"] for b in data["bids"]], [bid.pk])
        self.assertEqual(len(data["drivers"]), 1)

    def test_public_car_position_is_approximate(self):
        make_online_driver(
            make_user("other_driver"),
            position=("43.201876", "76.892411"),
        )

        car = self.client.get(
            reverse("rides:live_state")
        ).json()["drivers"][0]

        self.assertEqual(car["lat"], 43.202)
        self.assertEqual(car["lng"], 76.892)

    def test_stale_and_offline_cars_are_hidden(self):
        stale = make_online_driver(make_user("stale"))
        DriverPresence.objects.filter(pk=stale.pk).update(
            location_updated_at=timezone.now() - timedelta(minutes=10),
        )
        offline = make_online_driver(make_user("offline"))
        offline.is_online = False
        offline.save()

        data = self.client.get(reverse("rides:live_state")).json()

        self.assertEqual(data["drivers"], [])

    def test_expired_and_taken_bids_are_hidden(self):
        make_bid(
            make_user("late"),
            created_at=timezone.now() - timedelta(hours=1),
        )
        make_bid(
            make_user("taken"),
            status=RideRequest.STATUS_ACCEPTED,
        )

        data = self.client.get(reverse("rides:live_state")).json()

        self.assertEqual(data["bids"], [])

    def test_blocked_users_are_hidden_both_ways(self):
        blocked_client = make_user("blocked_client")
        blocking_driver = make_user("blocking_driver")
        make_bid(blocked_client)
        make_online_driver(blocking_driver)

        BlockedUser.objects.create(
            blocker=self.driver,
            blocked=blocked_client,
        )
        BlockedUser.objects.create(
            blocker=blocking_driver,
            blocked=self.driver,
        )

        data = self.client.get(reverse("rides:live_state")).json()

        self.assertEqual(data["bids"], [])
        self.assertEqual(data["drivers"], [])


class DriverPresenceTests(TestCase):
    def setUp(self):
        self.driver = make_user("driver")
        self.client.force_login(self.driver)

    def go_online(self, seats=3):
        return self.client.post(
            reverse("rides:live_driver_online"),
            {"seats": seats, "car_brand": "Kia", "car_model": "Rio"},
        )

    def test_driver_goes_online_and_shares_position(self):
        self.assertEqual(self.go_online().status_code, 200)

        response = self.client.post(
            reverse("rides:live_driver_location"),
            {"latitude": MEGA[0], "longitude": MEGA[1], "heading": 90},
        )

        self.assertEqual(response.status_code, 200)

        presence = DriverPresence.objects.get(driver=self.driver)
        self.assertTrue(presence.is_online)
        self.assertEqual(presence.seats, 3)
        self.assertEqual(presence.car_label, "Kia Rio")
        self.assertEqual(presence.latitude, Decimal(MEGA[0]))
        self.assertIsNotNone(presence.location_updated_at)

    def test_position_requires_being_online(self):
        response = self.client.post(
            reverse("rides:live_driver_location"),
            {"latitude": MEGA[0], "longitude": MEGA[1]},
        )

        self.assertEqual(response.status_code, 409)

    def test_position_outside_almaty_is_rejected(self):
        self.go_online()

        response = self.client.post(
            reverse("rides:live_driver_location"),
            {"latitude": "51.1694", "longitude": "71.4491"},
        )

        self.assertEqual(response.status_code, 400)

    def test_going_offline(self):
        self.go_online()
        self.client.post(reverse("rides:live_driver_offline"))

        self.assertFalse(
            DriverPresence.objects.get(driver=self.driver).is_online
        )

    def test_driver_page_ignores_an_old_position(self):
        self.go_online()
        self.client.post(
            reverse("rides:live_driver_location"),
            {"latitude": MEGA[0], "longitude": MEGA[1]},
        )

        config = self.client.get(
            reverse("rides:live_driver")
        ).context["config"]
        self.assertAlmostEqual(config["position"]["lat"], float(MEGA[0]))

        DriverPresence.objects.filter(driver=self.driver).update(
            location_updated_at=timezone.now() - timedelta(hours=3)
        )

        config = self.client.get(
            reverse("rides:live_driver")
        ).context["config"]
        self.assertIsNone(config["position"])

    @mock.patch(
        "rides.forms.reverse_geocode",
        return_value="Dostyk Ave 5",
    )
    def test_driver_sets_destination_with_a_pin(self, reverse_geocode):
        response = self.client.post(
            reverse("rides:live_driver_destination"),
            {"destination_lat": DOSTYK[0], "destination_lng": DOSTYK[1]},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["destination"],
            {
                "name": "Dostyk Ave 5",
                "lat": float(DOSTYK[0]),
                "lng": float(DOSTYK[1]),
            },
        )

        presence = DriverPresence.objects.get(driver=self.driver)
        self.assertEqual(presence.destination_latitude, Decimal(DOSTYK[0]))

        config = self.client.get(
            reverse("rides:live_driver")
        ).context["config"]
        self.assertEqual(config["destination"]["name"], "Dostyk Ave 5")

    @mock.patch(
        "rides.forms.geocode_location",
        return_value=(Decimal("43.352100"), Decimal("77.040500")),
    )
    def test_driver_sets_destination_by_address(self, geocode):
        response = self.client.post(
            reverse("rides:live_driver_destination"),
            {"destination_name": "Almaty Airport"},
        )

        self.assertEqual(response.status_code, 200)
        geocode.assert_called_once_with("Almaty Airport")
        self.assertEqual(
            response.json()["destination"]["name"],
            "Almaty Airport",
        )

    def test_destination_outside_almaty_is_rejected(self):
        response = self.client.post(
            reverse("rides:live_driver_destination"),
            {"destination_lat": "51.1694", "destination_lng": "71.4491"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            DriverPresence.objects.filter(
                driver=self.driver,
                destination_latitude__isnull=False,
            ).exists()
        )

    def test_driver_clears_destination(self):
        self.client.post(
            reverse("rides:live_driver_destination"),
            {
                "destination_name": "Home",
                "destination_lat": DOSTYK[0],
                "destination_lng": DOSTYK[1],
            },
        )

        response = self.client.post(
            reverse("rides:live_driver_destination"),
            {"clear": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["destination"])
        self.assertIsNone(
            DriverPresence.objects.get(
                driver=self.driver
            ).destination_latitude
        )


class PickBidsTests(TestCase):
    def setUp(self):
        self.driver = make_user("driver")
        self.presence = make_online_driver(self.driver, seats=4)
        self.client.force_login(self.driver)

    def pick(self, *bids):
        return self.client.post(
            reverse("rides:live_accept_bids"),
            {"bid_ids": [bid.pk for bid in bids]},
        )

    def test_driver_picks_several_bids_into_one_live_ride(self):
        first = make_bid(make_user("anna"), seats=1)
        second = make_bid(make_user("bek"), seats=2)

        response = self.pick(first, second)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(
            sorted(data["accepted"]),
            sorted([first.pk, second.pk]),
        )

        ride = Ride.objects.get()
        self.assertTrue(ride.is_live)
        self.assertEqual(ride.driver, self.driver)
        self.assertEqual(ride.remaining_seats, 1)
        self.assertEqual(ride.car_brand, "Toyota")

        for bid in (first, second):
            bid.refresh_from_db()
            self.assertEqual(bid.status, RideRequest.STATUS_ACCEPTED)
            self.assertEqual(bid.ride, ride)

        self.assertEqual(len(data["trip"]["passengers"]), 2)

    def test_later_picks_join_the_same_ride_until_full(self):
        self.pick(make_bid(make_user("anna"), seats=2))
        self.pick(make_bid(make_user("bek"), seats=2))

        ride = Ride.objects.get()
        self.assertEqual(ride.requests.count(), 2)
        self.assertEqual(ride.status, Ride.STATUS_FULL)

    def test_too_many_seats_accepts_nothing(self):
        first = make_bid(make_user("anna"), seats=3)
        second = make_bid(make_user("bek"), seats=2)

        response = self.pick(first, second)

        self.assertEqual(response.status_code, 409)
        self.assertFalse(Ride.objects.exists())
        first.refresh_from_db()
        self.assertEqual(first.status, RideRequest.STATUS_PENDING)

    def test_bids_taken_by_someone_else_are_skipped(self):
        free = make_bid(make_user("anna"))
        taken = make_bid(
            make_user("bek"),
            status=RideRequest.STATUS_ACCEPTED,
        )

        data = self.pick(free, taken).json()

        self.assertEqual(data["accepted"], [free.pk])
        self.assertEqual(data["unavailable"], [taken.pk])

    def test_cannot_pick_when_all_bids_are_gone(self):
        cancelled = make_bid(
            make_user("anna"),
            status=RideRequest.STATUS_CANCELLED,
        )

        self.assertEqual(self.pick(cancelled).status_code, 409)
        self.assertFalse(Ride.objects.exists())

    def test_must_be_online_to_pick(self):
        self.presence.is_online = False
        self.presence.save()

        response = self.pick(make_bid(make_user("anna")))

        self.assertEqual(response.status_code, 409)

    def test_cannot_pick_own_or_blocked_bids(self):
        own = make_bid(self.driver)
        blocked_client = make_user("blocked")
        blocked = make_bid(blocked_client)
        BlockedUser.objects.create(
            blocker=blocked_client,
            blocked=self.driver,
        )

        self.assertEqual(self.pick(own, blocked).status_code, 409)

    def test_finish_trip_frees_the_driver(self):
        self.pick(make_bid(make_user("anna")))

        response = self.client.post(reverse("rides:live_finish_trip"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Ride.objects.get().status, Ride.STATUS_COMPLETED)

        self.pick(make_bid(make_user("bek")))
        self.assertEqual(Ride.objects.filter(is_live=True).count(), 2)

    def test_live_rides_stay_out_of_planned_ride_lists(self):
        self.pick(make_bid(make_user("anna")))

        response = self.client.get(reverse("rides:driver_ride_list"))

        self.assertEqual(len(response.context["rides"]), 0)


class TrackingTests(TestCase):
    def setUp(self):
        self.driver = make_user("driver")
        self.passenger = make_user("passenger")
        self.presence = make_online_driver(self.driver)

        self.client.force_login(self.driver)
        self.bid = make_bid(self.passenger)
        self.client.post(
            reverse("rides:live_accept_bids"),
            {"bid_ids": [self.bid.pk]},
        )
        self.client.force_login(self.passenger)

    def test_passenger_sees_exact_driver_position_and_eta(self):
        data = self.client.get(
            reverse(
                "rides:tracking_driver_location",
                kwargs={"pk": self.bid.pk},
            )
        ).json()

        self.assertTrue(data["online"])
        self.assertEqual(data["lat"], float(MEGA[0]))
        self.assertGreaterEqual(data["eta_minutes"], 1)

    def test_other_users_cannot_track(self):
        self.client.force_login(make_user("stranger"))

        response = self.client.get(
            reverse(
                "rides:tracking_driver_location",
                kwargs={"pk": self.bid.pk},
            )
        )

        self.assertEqual(response.status_code, 404)

    def test_tracking_page_uses_the_bid_pins(self):
        response = self.client.get(
            reverse("rides:ride_tracking", kwargs={"pk": self.bid.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["map_data"]["start_latitude"],
            float(ABAY[0]),
        )

    def test_tracking_page_works_without_coordinates(self):
        ride = Ride.objects.create(
            driver=self.driver,
            start_name="A",
            destination_name="B",
            departure_time=timezone.now(),
            available_seats=3,
        )
        request = RideRequest.objects.create(
            ride=ride,
            passenger=self.passenger,
            pickup_point="A",
            dropoff_point="B",
            offered_price=Decimal("1000"),
            status=RideRequest.STATUS_ACCEPTED,
        )

        response = self.client.get(
            reverse("rides:ride_tracking", kwargs={"pk": request.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["map_data"])


class RideFormGeocodingTests(TestCase):
    def form_data(self, **extra):
        data = {
            "start_name": "Abay",
            "destination_name": "Dostyk",
            "departure_time": "2030-01-01T09:00",
            "available_seats": 3,
            "car_brand": "Toyota",
            "car_model": "Camry",
            "trip_type": "single",
        }
        data.update(extra)
        return data

    @mock.patch("rides.forms.geocode_location")
    def test_new_ride_gets_coordinates(self, geocode):
        geocode.side_effect = [
            (Decimal(ABAY[0]), Decimal(ABAY[1])),
            (Decimal(DOSTYK[0]), Decimal(DOSTYK[1])),
        ]

        form = RideForm(self.form_data())
        self.assertTrue(form.is_valid(), form.errors)

        ride = form.save(commit=False)
        self.assertEqual(ride.start_latitude, Decimal(ABAY[0]))
        self.assertEqual(ride.destination_longitude, Decimal(DOSTYK[1]))

    @mock.patch(
        "rides.forms.geocode_location",
        side_effect=GeocodingError('"Nowhere" not found.'),
    )
    def test_unknown_place_is_a_form_error(self, geocode):
        form = RideForm(self.form_data())

        self.assertFalse(form.is_valid())
        self.assertIn("start_name", form.errors)

    @mock.patch(
        "rides.forms.geocode_location",
        side_effect=GeocodingUnavailable("down"),
    )
    def test_service_outage_still_saves_the_ride(self, geocode):
        form = RideForm(self.form_data())

        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.geocoding_unavailable)
        self.assertIsNone(form.save(commit=False).start_latitude)


class ClientSearchRequestTests(TestCase):
    def setUp(self):
        from matches.models import Swipe

        self.driver = make_user("driver")
        self.passenger = make_user("passenger")

        for a, b in (
            (self.driver, self.passenger),
            (self.passenger, self.driver),
        ):
            Swipe.objects.create(from_user=a, to_user=b, action="like")

        self.ride = Ride.objects.create(
            driver=self.driver,
            start_name="Abay",
            destination_name="Dostyk",
            departure_time=timezone.now() + timedelta(days=1),
            available_seats=3,
        )
        self.client.force_login(self.passenger)

    def test_choosing_a_driver_replaces_the_saved_search_request(self):
        departure = timezone.localtime(self.ride.departure_time)
        self.client.post(
            reverse("rides:client_ride_list"),
            {
                "start_name": "Abay",
                "destination_name": "Dostyk",
                "preferred_date": departure.date().isoformat(),
                "preferred_time": departure.strftime("%H:%M"),
                "seats_requested": 1,
                "offered_price": "1500",
            },
        )
        search_request = RideRequest.objects.get(ride__isnull=True)

        response = self.client.post(
            reverse("rides:request_ride", kwargs={"pk": self.ride.pk}),
            {
                "pickup_point": "Abay",
                "dropoff_point": "Dostyk",
                "seats_requested": 1,
                "offered_price": "1500",
                "trip_type": "single",
                "open_request": str(search_request.pk),
            },
        )

        self.assertEqual(response.status_code, 302)
        search_request.refresh_from_db()
        self.assertEqual(
            search_request.status,
            RideRequest.STATUS_CANCELLED,
        )
        self.assertEqual(
            RideRequest.objects.filter(
                status=RideRequest.STATUS_PENDING,
            ).count(),
            1,
        )

    def test_bad_open_request_value_is_ignored(self):
        response = self.client.post(
            reverse("rides:request_ride", kwargs={"pk": self.ride.pk}),
            {
                "pickup_point": "Abay",
                "dropoff_point": "Dostyk",
                "seats_requested": 1,
                "offered_price": "1500",
                "trip_type": "single",
                "open_request": "not-a-number",
            },
        )

        self.assertEqual(response.status_code, 302)


class GeocodeRidesCommandTests(TestCase):
    @mock.patch("rides.management.commands.geocode_rides.time.sleep")
    @mock.patch(
        "rides.management.commands.geocode_rides.geocode_location",
        return_value=(Decimal(ABAY[0]), Decimal(ABAY[1])),
    )
    def test_fills_missing_coordinates(self, geocode, sleep):
        from django.core.management import call_command

        ride = Ride.objects.create(
            driver=make_user("driver"),
            start_name="Abay",
            destination_name="Dostyk",
            departure_time=timezone.now(),
            available_seats=3,
        )

        call_command("geocode_rides", stdout=mock.MagicMock())

        ride.refresh_from_db()
        self.assertEqual(ride.start_latitude, Decimal(ABAY[0]))
        self.assertEqual(ride.destination_longitude, Decimal(ABAY[1]))


class BasemapTests(TestCase):
    def setUp(self):
        import tempfile

        handle = tempfile.NamedTemporaryFile(delete=False)
        handle.write(bytes(range(256)) * 4)
        handle.close()
        self.path = handle.name
        self.addCleanup(lambda: __import__("os").remove(self.path))

    def get(self, **headers):
        with self.settings(
            RIDE_MAP_PMTILES_FILE=self.path,
            RIDE_MAP_PMTILES_URL="",
        ):
            return self.client.get(reverse("basemap"), headers=headers)

    def body(self, response):
        if response.streaming:
            return b"".join(response.streaming_content)
        return response.content

    def test_range_request_returns_partial_content(self):
        response = self.get(Range="bytes=10-19")

        self.assertEqual(response.status_code, 206)
        self.assertEqual(response["Content-Range"], "bytes 10-19/1024")
        self.assertEqual(self.body(response), bytes(range(10, 20)))
        self.assertEqual(response["Accept-Ranges"], "bytes")

    def test_open_ended_and_suffix_ranges(self):
        self.assertEqual(len(self.body(self.get(Range="bytes=1000-"))), 24)
        self.assertEqual(
            self.body(self.get(Range="bytes=-4")),
            bytes([252, 253, 254, 255]),
        )

    def test_range_past_the_end_is_rejected(self):
        self.assertEqual(self.get(Range="bytes=5000-").status_code, 416)

    def test_whole_file_without_range(self):
        response = self.get()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.body(response)), 1024)

    def test_missing_map_is_404_and_pages_fall_back(self):
        with self.settings(
            RIDE_MAP_PMTILES_FILE="/nonexistent.pmtiles",
            RIDE_MAP_PMTILES_URL="",
        ):
            self.assertEqual(
                self.client.get(reverse("basemap")).status_code,
                404,
            )
            self.client.force_login(make_user("viewer"))
            response = self.client.get(reverse("rides:live_client"))

        self.assertContains(response, 'data-pmtiles-url=""')

    def test_pages_point_at_the_map(self):
        self.client.force_login(make_user("viewer"))

        with self.settings(
            RIDE_MAP_PMTILES_FILE=self.path,
            RIDE_MAP_PMTILES_URL="",
        ):
            response = self.client.get(reverse("rides:live_client"))

        self.assertContains(
            response,
            'data-pmtiles-url="/maps/almaty.pmtiles"',
        )
        self.assertNotContains(response, "unpkg.com")


def road_elements():
    """
    A tiny street grid near Abay Avenue:

        1 --- 2 --> 3
        |     :     |
        |     7     |
        |     :     |
        4 --------- 5 --> 6 (dead end, one way in)

    2-3 is one-way eastbound, 2-7-5 is a private shortcut
    and 5->6 is a one-way street with no way back out.
    """

    nodes = {
        1: (43.2400, 76.9400),
        2: (43.2400, 76.9450),
        3: (43.2400, 76.9500),
        4: (43.2350, 76.9400),
        5: (43.2350, 76.9500),
        6: (43.2350, 76.9550),
        7: (43.2375, 76.9450),
    }
    elements = [
        {"type": "node", "id": node_id, "lat": lat, "lon": lng}
        for node_id, (lat, lng) in nodes.items()
    ]
    ways = [
        (10, [1, 2], {"highway": "residential"}),
        (11, [2, 3], {"highway": "primary", "oneway": "yes"}),
        (12, [3, 5], {"highway": "residential"}),
        (13, [1, 4], {"highway": "residential"}),
        (14, [4, 5], {"highway": "residential"}),
        (17, [2, 7, 5], {"highway": "service", "access": "private"}),
        (15, [5, 6], {"highway": "residential", "oneway": "yes"}),
        (16, [3, 5], {"highway": "footway"}),
    ]
    elements += [
        {"type": "way", "id": way_id, "nodes": node_ids, "tags": tags}
        for way_id, node_ids, tags in ways
    ]
    return elements


class RoadRouterTests(TestCase):
    def setUp(self):
        import gzip
        import json
        import tempfile

        from .management.commands.build_road_graph import build_graph
        from . import roads

        self.graph_data = build_graph(road_elements())

        handle = tempfile.NamedTemporaryFile(suffix=".json.gz", delete=False)
        handle.close()
        self.path = handle.name
        self.addCleanup(lambda: __import__("os").remove(self.path))

        with gzip.open(self.path, "wt", encoding="utf-8") as out:
            json.dump(self.graph_data, out)

        self.roads = roads
        self.override = self.settings(RIDE_ROAD_GRAPH_FILE=self.path)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.reset()
        self.addCleanup(self.reset)

    def reset(self):
        self.roads._graph = None
        self.roads._cached_route.cache_clear()

    def test_builder_skips_private_roads_footways_and_dead_ends(self):
        # The private shortcut, the footway and the one-way trap
        # 5->6 are left out; 1, 2, 3, 4, 5 and five streets remain.
        self.assertEqual(len(self.graph_data["nodes"]) // 2, 5)
        self.assertEqual(len(self.graph_data["edges"]), 5)

    def test_route_follows_the_roads(self):
        result = self.roads.route([(43.2400, 76.9400), (43.2400, 76.9500)])

        self.assertGreater(result["distance_m"], 0)
        self.assertGreater(result["duration_s"], 0)
        self.assertEqual(result["coordinates"][0], [43.24, 76.94])
        self.assertEqual(result["coordinates"][-1], [43.24, 76.95])

    def test_one_way_street_forces_a_detour(self):
        east = self.roads.route([(43.2400, 76.9450), (43.2400, 76.9500)])
        west = self.roads.route([(43.2400, 76.9500), (43.2400, 76.9450)])

        # Eastbound uses the one-way street directly; westbound has
        # to go round 3 -> 5 -> 4 -> 1 -> 2, not the private road.
        self.assertLess(east["distance_m"], 500)
        self.assertGreater(west["distance_m"], 2000)
        self.assertNotIn([43.2375, 76.945], west["coordinates"])
        self.assertIn([43.235, 76.94], west["coordinates"])

    def test_route_endpoint(self):
        self.client.force_login(make_user("driver"))

        response = self.client.get(
            reverse("rides:road_route"),
            {"points": "43.2400,76.9400;43.2400,76.9500"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["coordinates"])

    def test_route_endpoint_validates_points(self):
        self.client.force_login(make_user("driver"))
        url = reverse("rides:road_route")

        for points in ("", "43.24,76.94", "nonsense", "51.1,71.4;43.24,76.94"):
            response = self.client.get(url, {"points": points})
            self.assertEqual(response.status_code, 400, points)

    def test_route_endpoint_without_a_graph(self):
        self.override.disable()

        with self.settings(RIDE_ROAD_GRAPH_FILE="/nonexistent.json.gz"):
            self.reset()
            self.client.force_login(make_user("driver"))
            response = self.client.get(
                reverse("rides:road_route"),
                {"points": "43.2400,76.9400;43.2400,76.9500"},
            )

        self.override.enable()
        self.assertEqual(response.status_code, 503)


class LiveMapConsumerTests(TransactionTestCase):
    def setUp(self):
        self.viewer = make_user("viewer")
        self.blocked = make_user("blocked")
        BlockedUser.objects.create(
            blocker=self.viewer,
            blocked=self.blocked,
        )

    async def connect(self, user):
        communicator = WebsocketCommunicator(
            LiveMapConsumer.as_asgi(),
            "/ws/rides/live/",
        )
        communicator.scope["user"] = user
        connected, _ = await communicator.connect()
        return communicator, connected

    async def test_events_reach_the_map_except_from_blocked_users(self):
        communicator, connected = await self.connect(self.viewer)
        self.assertTrue(connected)

        layer = get_channel_layer()

        await layer.group_send(
            LIVE_MAP_GROUP,
            {
                "type": "live.event",
                "owner_id": self.blocked.pk,
                "payload": {"type": "bid.new", "bid": {"id": 1}},
            },
        )
        await layer.group_send(
            LIVE_MAP_GROUP,
            {
                "type": "live.event",
                "owner_id": None,
                "payload": {"type": "bid.removed", "bid_id": 2},
            },
        )

        message = await communicator.receive_json_from()
        self.assertEqual(message, {"type": "bid.removed", "bid_id": 2})
        self.assertTrue(await communicator.receive_nothing())

        await communicator.disconnect()

    async def test_anonymous_users_are_refused(self):
        from django.contrib.auth.models import AnonymousUser

        _, connected = await self.connect(AnonymousUser())

        self.assertFalse(connected)

    async def test_route_is_registered(self):
        from config.asgi import application

        user = await database_sync_to_async(make_user)("router")
        communicator = WebsocketCommunicator(
            application,
            "/ws/rides/live/",
        )
        communicator.scope["user"] = user

        connected, _ = await communicator.connect()
        self.assertTrue(connected)

        await communicator.disconnect()
