from django.urls import path

from . import live_views, views


app_name = "rides"

urlpatterns = [
    # Home pages
    path(
        "",
        views.ride_home,
        name="ride_home",
    ),
    path(
        "drivers/",
        views.ride_list,
        name="driver_ride_list",
    ),
    path(
        "clients/",
        views.client_ride_list,
        name="client_ride_list",
    ),

    # Live ride map
    path(
        "live/order/",
        live_views.live_client,
        name="live_client",
    ),
    path(
        "live/drive/",
        live_views.live_driver,
        name="live_driver",
    ),
    path(
        "live/state/",
        live_views.live_state,
        name="live_state",
    ),
    path(
        "live/bids/",
        live_views.create_live_bid,
        name="live_create_bid",
    ),
    path(
        "live/bids/<int:pk>/cancel/",
        live_views.cancel_live_bid,
        name="live_cancel_bid",
    ),
    path(
        "live/bids/accept/",
        live_views.accept_live_bids,
        name="live_accept_bids",
    ),
    path(
        "live/driver/online/",
        live_views.driver_go_online,
        name="live_driver_online",
    ),
    path(
        "live/driver/offline/",
        live_views.driver_go_offline,
        name="live_driver_offline",
    ),
    path(
        "live/driver/destination/",
        live_views.driver_destination,
        name="live_driver_destination",
    ),
    path(
        "live/driver/location/",
        live_views.driver_location,
        name="live_driver_location",
    ),
    path(
        "live/route/",
        live_views.road_route,
        name="road_route",
    ),
    path(
        "live/trip/finish/",
        live_views.finish_live_trip,
        name="live_finish_trip",
    ),
    path(
        "requests/<int:pk>/tracking/driver/",
        live_views.tracking_driver_location,
        name="tracking_driver_location",
    ),

    # Driver rides
    path(
        "create/",
        views.create_ride,
        name="create_ride",
    ),
    path(
        "activity/",
        views.ride_activity,
        name="ride_activity",
    ),
    path(
        "requests/<int:pk>/tracking/",
        views.ride_tracking,
        name="ride_tracking",
    ),
    path(
        "<int:pk>/",
        views.ride_detail,
        name="ride_detail",
    ),
    path(
        "<int:pk>/edit/",
        views.edit_ride,
        name="edit_ride",
    ),
    path(
        "<int:pk>/cancel/",
        views.cancel_ride,
        name="cancel_ride",
    ),
    path(
        "<int:pk>/request/",
        views.request_ride,
        name="request_ride",
    ),

    # Open passenger requests
    path(
        "requests/<int:request_pk>/rides/<int:ride_pk>/accept/",
        views.accept_open_request,
        name="accept_open_request",
    ),
    path(
        "requests/<int:request_pk>/decline/",
        views.decline_open_request,
        name="decline_open_request",
    ),

    # Existing ride requests
    path(
        "requests/<int:pk>/accept/",
        views.accept_request,
        name="accept_request",
    ),
    path(
        "requests/<int:pk>/reject/",
        views.reject_request,
        name="reject_request",
    ),
]
