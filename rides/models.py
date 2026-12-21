from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils.translation import gettext_lazy as _


TRIP_SINGLE = "single"
TRIP_RECURRING = "recurring"

TRIP_TYPE_CHOICES = [
    (TRIP_SINGLE, _("Single trip")),
    (TRIP_RECURRING, _("Recurring trip")),
]


class Ride(models.Model):
    STATUS_PLANNED = "planned"
    STATUS_FULL = "full"
    STATUS_CANCELLED = "cancelled"
    STATUS_COMPLETED = "completed"

    STATUS_CHOICES = [
        (STATUS_PLANNED, _("Planned")),
        (STATUS_FULL, _("Full")),
        (STATUS_CANCELLED, _("Cancelled")),
        (STATUS_COMPLETED, _("Completed")),
    ]

    # Exposed on the class so templates can
    # compare against ride.TRIP_RECURRING.
    TRIP_SINGLE = TRIP_SINGLE
    TRIP_RECURRING = TRIP_RECURRING

    driver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="rides_created",
    )

    start_name = models.CharField(
        max_length=255,
    )

    destination_name = models.CharField(
        max_length=255,
    )

    start_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    start_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    destination_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    destination_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    departure_time = models.DateTimeField()

    available_seats = models.PositiveIntegerField()

    description = models.TextField(
        blank=True,
    )

    car_brand = models.CharField(
        max_length=100,
        blank=True,
    )

    car_model = models.CharField(
        max_length=100,
        blank=True,
    )

    car_year = models.PositiveIntegerField(
        null=True,
        blank=True,
    )

    car_image = models.ImageField(
        upload_to="ride_cars/",
        blank=True,
    )

    trip_type = models.CharField(
        max_length=20,
        choices=TRIP_TYPE_CHOICES,
        default=TRIP_SINGLE,
    )

    recurring_days = models.CharField(
        max_length=100,
        blank=True,
        help_text=(
            "Comma-separated days, for example: "
            "monday,tuesday,wednesday"
        ),
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PLANNED,
    )

    # A live ride is created automatically when an
    # online driver picks client bids on the live map.
    is_live = models.BooleanField(
        default=False,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    def __str__(self):
        return (
            f"{self.start_name} to "
            f"{self.destination_name}"
        )

    @property
    def remaining_seats(self):
        reserved = self.requests.filter(
            status=RideRequest.STATUS_ACCEPTED,
        ).aggregate(
            total=Sum("seats_requested"),
        )["total"] or 0

        return max(
            self.available_seats - reserved,
            0,
        )


class RideRequest(models.Model):
    STATUS_PENDING = "pending"
    STATUS_ACCEPTED = "accepted"
    STATUS_REJECTED = "rejected"
    STATUS_CANCELLED = "cancelled"

    STATUS_CHOICES = [
        (STATUS_PENDING, _("Pending")),
        (STATUS_ACCEPTED, _("Accepted")),
        (STATUS_REJECTED, _("Rejected")),
        (STATUS_CANCELLED, _("Cancelled")),
    ]

    TRIP_SINGLE = TRIP_SINGLE
    TRIP_RECURRING = TRIP_RECURRING

    ride = models.ForeignKey(
        Ride,
        on_delete=models.CASCADE,
        related_name="requests",
        null=True,
        blank=True,
    )

    passenger = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ride_requests",
    )

    rejected_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="declined_ride_requests",
        blank=True,
    )

    seats_requested = models.PositiveIntegerField(
        default=1,
    )

    pickup_point = models.CharField(
        max_length=255,
    )

    dropoff_point = models.CharField(
        max_length=255,
    )

    # Instant ("ride now") bids are posted from the
    # live map and carry exact map coordinates.
    is_instant = models.BooleanField(
        default=False,
    )

    pickup_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    pickup_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    dropoff_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    dropoff_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    offered_price = models.DecimalField(
        max_digits=8,
        decimal_places=2,
    )

    preferred_date = models.DateField(
        null=True,
        blank=True,
    )

    preferred_time = models.TimeField(
        null=True,
        blank=True,
    )

    trip_type = models.CharField(
        max_length=20,
        choices=TRIP_TYPE_CHOICES,
        default=TRIP_SINGLE,
    )

    recurring_days = models.CharField(
        max_length=100,
        blank=True,
        help_text=(
            "Comma-separated days, for example: "
            "monday,tuesday,wednesday"
        ),
    )

    message = models.TextField(
        blank=True,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_PENDING,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    def __str__(self):
        return (
            f"{self.passenger} | "
            f"{self.pickup_point} → "
            f"{self.dropoff_point} "
            f"({self.status})"
        )


class DriverPresence(models.Model):
    """
    A driver's live status on the ride map:
    whether they are online, where their car is,
    and the live ride they are currently filling.
    """

    driver = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="ride_presence",
    )

    is_online = models.BooleanField(
        default=False,
    )

    latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    heading = models.FloatField(
        null=True,
        blank=True,
    )

    seats = models.PositiveSmallIntegerField(
        default=4,
    )

    car_brand = models.CharField(
        max_length=100,
        blank=True,
    )

    car_model = models.CharField(
        max_length=100,
        blank=True,
    )

    live_ride = models.ForeignKey(
        Ride,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    location_updated_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    # Where the driver is heading; used to draw their route
    # and to find client bids along it.
    destination_name = models.CharField(
        max_length=255,
        blank=True,
    )

    destination_latitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    destination_longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
    )

    def __str__(self):
        state = "online" if self.is_online else "offline"
        return f"{self.driver} ({state})"

    @property
    def car_label(self):
        return " ".join(
            part
            for part in (self.car_brand, self.car_model)
            if part
        )
