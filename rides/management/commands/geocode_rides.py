"""Fill in map coordinates for rides saved without them."""

import time

from django.core.management.base import BaseCommand
from django.db.models import Q

from rides.geocoding import GeocodingError, geocode_location
from rides.models import Ride


class Command(BaseCommand):
    help = (
        "Geocode the start and destination of rides that have "
        "no coordinates, so they appear on the ride maps."
    )

    def handle(self, *args, **options):
        rides = Ride.objects.filter(
            Q(start_latitude__isnull=True)
            | Q(destination_latitude__isnull=True)
        )

        located = 0

        for ride in rides:
            try:
                start = geocode_location(ride.start_name)
                # Nominatim allows one request per second.
                time.sleep(1)
                destination = geocode_location(ride.destination_name)
                time.sleep(1)
            except GeocodingError as exc:
                self.stdout.write(
                    f"Ride {ride.pk} ({ride}): skipped, {exc}"
                )
                continue

            ride.start_latitude, ride.start_longitude = start
            (
                ride.destination_latitude,
                ride.destination_longitude,
            ) = destination
            ride.save(
                update_fields=[
                    "start_latitude",
                    "start_longitude",
                    "destination_latitude",
                    "destination_longitude",
                ]
            )
            located += 1

        self.stdout.write(
            self.style.SUCCESS(f"Located {located} of {rides.count()} rides.")
        )
