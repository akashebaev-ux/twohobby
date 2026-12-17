from django.contrib import admin

from .models import DriverPresence, Ride, RideRequest


@admin.register(Ride)
class RideAdmin(admin.ModelAdmin):
    list_display = (
        "driver",
        "start_name",
        "destination_name",
        "departure_time",
        "available_seats",
        "status",
        "is_live",
    )

    list_filter = (
        "status",
        "is_live",
        "departure_time",
    )

    search_fields = (
        "driver__username",
        "start_name",
        "destination_name",
    )


@admin.register(RideRequest)
class RideRequestAdmin(admin.ModelAdmin):
    list_display = (
        "passenger",
        "pickup_point",
        "dropoff_point",
        "offered_price",
        "seats_requested",
        "status",
        "is_instant",
        "created_at",
    )

    list_filter = (
        "status",
        "is_instant",
    )

    search_fields = (
        "passenger__username",
        "pickup_point",
        "dropoff_point",
    )


@admin.register(DriverPresence)
class DriverPresenceAdmin(admin.ModelAdmin):
    list_display = (
        "driver",
        "is_online",
        "seats",
        "car_brand",
        "car_model",
        "location_updated_at",
    )

    list_filter = ("is_online",)
