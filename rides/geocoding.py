from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings
from django.utils.translation import gettext as _


NOMINATIM_URL = (
    "https://nominatim.openstreetmap.org/search"
)

NOMINATIM_REVERSE_URL = (
    "https://nominatim.openstreetmap.org/reverse"
)

# left, top, right, bottom
ALMATY_VIEWBOX = (
    "76.70,43.40,"
    "77.20,43.05"
)

ALMATY_MIN_LAT = Decimal("43.05")
ALMATY_MAX_LAT = Decimal("43.40")

ALMATY_MIN_LON = Decimal("76.70")
ALMATY_MAX_LON = Decimal("77.20")


class GeocodingError(Exception):
    """Raised when geocoding fails."""


class GeocodingUnavailable(GeocodingError):
    """Raised when the geocoding service cannot be reached."""


def is_inside_almaty(latitude, longitude):
    """
    Return True if coordinates are
    inside the Almaty area.
    """

    return (
        ALMATY_MIN_LAT <= latitude <= ALMATY_MAX_LAT
        and
        ALMATY_MIN_LON <= longitude <= ALMATY_MAX_LON
    )


def geocode_location(location_name):
    """
    Convert a location name
    into latitude and longitude.
    """

    if not location_name.strip():
        raise GeocodingError(
            _("Location cannot be empty.")
        )

    params = {
        "q": f"{location_name}, Almaty, Kazakhstan",
        "format": "jsonv2",
        "limit": 1,
        "countrycodes": "kz",
        "viewbox": ALMATY_VIEWBOX,
        "bounded": 1,
    }

    headers = {
        "User-Agent": settings.GEOCODING_USER_AGENT,
    }

    try:
        response = requests.get(
            NOMINATIM_URL,
            params=params,
            headers=headers,
            timeout=10,
        )

        response.raise_for_status()

        results = response.json()

    except (requests.RequestException, ValueError) as exc:
        raise GeocodingUnavailable(
            _("Geocoding service unavailable.")
        ) from exc

    if not results:
        raise GeocodingError(
            _("“%(place)s” was not found.") % {"place": location_name}
        )

    try:
        latitude = Decimal(results[0]["lat"])
        longitude = Decimal(results[0]["lon"])

    except (
        KeyError,
        InvalidOperation,
    ) as exc:
        raise GeocodingError(
            _("Invalid location data.")
        ) from exc

    if not is_inside_almaty(
        latitude,
        longitude,
    ):
        raise GeocodingError(
            _("Location must be inside Almaty.")
        )

    return (
        latitude,
        longitude,
    )


def reverse_geocode(latitude, longitude):
    """
    Return a short address for a map pin,
    or an empty string if none is available.
    """

    params = {
        "lat": str(latitude),
        "lon": str(longitude),
        "format": "jsonv2",
        "zoom": 18,
        "addressdetails": 1,
    }

    headers = {
        "User-Agent": settings.GEOCODING_USER_AGENT,
    }

    try:
        response = requests.get(
            NOMINATIM_REVERSE_URL,
            params=params,
            headers=headers,
            timeout=5,
        )
        response.raise_for_status()
        result = response.json()

    except (requests.RequestException, ValueError):
        return ""

    address = result.get("address") or {}

    street = (
        address.get("road")
        or address.get("pedestrian")
        or address.get("neighbourhood")
        or ""
    )
    house = address.get("house_number", "")

    if street:
        return f"{street} {house}".strip()[:255]

    return (result.get("name") or "")[:255]
