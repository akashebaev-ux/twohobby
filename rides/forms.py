from decimal import ROUND_HALF_UP, Decimal

from django import forms
from django.utils.translation import gettext_lazy as _

from .geocoding import (
    GeocodingError,
    GeocodingUnavailable,
    geocode_location,
    is_inside_almaty,
    reverse_geocode,
)
from .models import (
    Ride,
    RideRequest,
    TRIP_RECURRING,
)

COORDINATE_STEP = Decimal("0.000001")
MAX_LIVE_SEATS = 8

CAR_MODELS = {
    "Toyota": [
        "Camry",
        "Corolla",
        "RAV4",
        "Land Cruiser",
        "Highlander",
        "Prius",
    ],
    "Hyundai": [
        "Accent",
        "Elantra",
        "Sonata",
        "Tucson",
        "Santa Fe",
    ],
    "Kia": [
        "Rio",
        "Cerato",
        "K5",
        "Sportage",
        "Sorento",
    ],
    "Chevrolet": [
        "Cobalt",
        "Nexia",
        "Malibu",
        "Tracker",
        "Tahoe",
    ],
    "Lexus": [
        "ES",
        "RX",
        "NX",
        "GX",
        "LX",
    ],
    "Mercedes-Benz": [
        "A-Class",
        "C-Class",
        "E-Class",
        "S-Class",
        "GLC",
        "GLE",
    ],
    "BMW": [
        "3 Series",
        "5 Series",
        "7 Series",
        "X3",
        "X5",
        "X7",
    ],
    "Audi": [
        "A3",
        "A4",
        "A6",
        "Q3",
        "Q5",
        "Q7",
    ],
    "Volkswagen": [
        "Polo",
        "Jetta",
        "Passat",
        "Tiguan",
        "Touareg",
    ],
    "Nissan": [
        "Almera",
        "Qashqai",
        "X-Trail",
        "Patrol",
    ],
    "Honda": [
        "Civic",
        "Accord",
        "CR-V",
        "Pilot",
    ],
    "Skoda": [
        "Rapid",
        "Octavia",
        "Superb",
        "Kodiaq",
    ],
    "Renault": [
        "Logan",
        "Duster",
        "Kaptur",
        "Arkana",
    ],
    "Other": [
        "Other",
    ],
}


CAR_BRAND_CHOICES = [
    ("", _("Choose car brand")),
] + [
    (brand, brand)
    for brand in CAR_MODELS
]

DAY_CHOICES = [
    ("monday", _("Monday")),
    ("tuesday", _("Tuesday")),
    ("wednesday", _("Wednesday")),
    ("thursday", _("Thursday")),
    ("friday", _("Friday")),
    ("saturday", _("Saturday")),
    ("sunday", _("Sunday")),
]


class ClientRideSearchForm(forms.Form):
    start_name = forms.CharField(
        label=_("From"),
        max_length=255,
        widget=forms.TextInput(
            attrs={
                "class": "ride-search-input",
                "placeholder": _("Pickup location"),
                "autocomplete": "off",
            },
        ),
    )

    destination_name = forms.CharField(
        label=_("To"),
        max_length=255,
        widget=forms.TextInput(
            attrs={
                "class": "ride-search-input",
                "placeholder": _("Destination"),
                "autocomplete": "off",
            },
        ),
    )

    preferred_date = forms.DateField(
        label=_("Date"),
        widget=forms.DateInput(
            attrs={
                "class": "ride-search-input",
                "type": "date",
            },
        ),
    )

    preferred_time = forms.TimeField(
        label=_("Time"),
        widget=forms.TimeInput(
            attrs={
                "class": "ride-search-input",
                "type": "time",
            },
        ),
    )

    seats_requested = forms.IntegerField(
        label=_("Passengers"),
        min_value=1,
        initial=1,
        widget=forms.NumberInput(
            attrs={
                "class": "ride-search-input",
                "min": "1",
            },
        ),
    )

    offered_price = forms.DecimalField(
        label=_("Your offer"),
        min_value=1,
        max_digits=8,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={
                "class": "ride-search-input",
                "placeholder": _("Price in ₸"),
                "min": "0",
                "step": "100",
            },
        ),
    )


class RideForm(forms.ModelForm):
    recurring_days = forms.MultipleChoiceField(
        choices=DAY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    car_brand = forms.ChoiceField(
        choices=CAR_BRAND_CHOICES,
        widget=forms.Select(
            attrs={
                "class": "driver-form-input",
                "id": "id_car_brand",
            }
        ),
    )

    car_model = forms.ChoiceField(
        choices=[
            ("", _("Choose car model")),
        ],
        widget=forms.Select(
            attrs={
                "class": "driver-form-input",
                "id": "id_car_model",
            }
        ),
    )

    class Meta:
        model = Ride

        fields = [
            "start_name",
            "destination_name",
            "departure_time",
            "available_seats",
            "car_brand",
            "car_model",
            "car_year",
            "car_image",
            "trip_type",
            "recurring_days",
            "description",
        ]

        widgets = {
            "start_name": forms.TextInput(
                attrs={
                    "class": "driver-form-input",
                    "placeholder": _("Starting point"),
                }
            ),
            "destination_name": forms.TextInput(
                attrs={
                    "class": "driver-form-input",
                    "placeholder": _("Destination"),
                }
            ),
            "departure_time": forms.DateTimeInput(
                attrs={
                    "class": "driver-form-input",
                    "type": "datetime-local",
                },
                format="%Y-%m-%dT%H:%M",
            ),
            "available_seats": forms.NumberInput(
                attrs={
                    "class": "driver-form-input",
                    "min": 1,
                    "max": 8,
                }
            ),
            "car_year": forms.NumberInput(
                attrs={
                    "class": "driver-form-input",
                    "min": 1980,
                    "max": 2030,
                    "placeholder": _("Car year"),
                }
            ),
            "car_image": forms.ClearableFileInput(
                attrs={
                    "class": "driver-file-input",
                    "accept": "image/*",
                }
            ),
            "trip_type": forms.Select(
                attrs={
                    "class": "driver-form-input",
                    "id": "id_trip_type",
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "driver-form-input",
                    "rows": 4,
                    "placeholder": (
                        _("Additional information about your trip")
                    ),
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["departure_time"].input_formats = [
            "%Y-%m-%dT%H:%M",
        ]

        selected_brand = ""

        if self.is_bound:
            selected_brand = self.data.get(
                "car_brand",
                "",
            )
        elif self.instance and self.instance.pk:
            selected_brand = self.instance.car_brand

        if selected_brand in CAR_MODELS:
            self.fields["car_model"].choices = [
                ("", _("Choose car model")),
            ] + [
                (model, model)
                for model in CAR_MODELS[selected_brand]
            ]

        selected_days = []

        if self.instance and self.instance.pk:
            if self.instance.recurring_days:
                selected_days = [
                    day.strip()
                    for day in (
                        self.instance.recurring_days.split(",")
                    )
                    if day.strip()
                ]

        self.initial["recurring_days"] = selected_days

    def clean(self):
        cleaned_data = super().clean()

        trip_type = cleaned_data.get("trip_type")
        recurring_days = cleaned_data.get(
            "recurring_days"
        )

        if (
            trip_type == TRIP_RECURRING
            and not recurring_days
        ):
            self.add_error(
                "recurring_days",
                (
                    _(
                        "Choose at least one day "
                        "for a recurring trip."
                    )
                ),
            )

        self.geocoded = {}
        self.geocoding_unavailable = False

        self._geocode_field(
            "start_name",
            "start_latitude",
        )
        self._geocode_field(
            "destination_name",
            "destination_latitude",
        )

        return cleaned_data

    def _geocode_field(self, field_name, latitude_attr):
        """
        Look up map coordinates for a place name so
        the ride can be drawn on the maps. A ride is
        still saved if the geocoding service is down.
        """

        name = (self.cleaned_data.get(field_name) or "").strip()

        if not name:
            return

        already_located = (
            self.instance.pk
            and field_name not in self.changed_data
            and getattr(self.instance, latitude_attr) is not None
        )

        if already_located:
            return

        try:
            self.geocoded[field_name] = geocode_location(name)
        except GeocodingUnavailable:
            self.geocoding_unavailable = True
            self.geocoded[field_name] = (None, None)
        except GeocodingError as exc:
            self.add_error(field_name, str(exc))

    def save(self, commit=True):
        ride = super().save(commit=False)

        for field_name, prefix in (
            ("start_name", "start"),
            ("destination_name", "destination"),
        ):
            if field_name in getattr(self, "geocoded", {}):
                latitude, longitude = self.geocoded[field_name]
                setattr(ride, f"{prefix}_latitude", latitude)
                setattr(ride, f"{prefix}_longitude", longitude)

        recurring_days = self.cleaned_data.get(
            "recurring_days",
            [],
        )

        ride.recurring_days = ",".join(
            recurring_days
        )

        if commit:
            ride.save()

        return ride


class RideRequestForm(forms.ModelForm):
    recurring_days = forms.MultipleChoiceField(
        choices=DAY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = RideRequest
        fields = [
            "pickup_point",
            "dropoff_point",
            "preferred_time",
            "seats_requested",
            "offered_price",
            "trip_type",
            "recurring_days",
            "message",
        ]

        widgets = {
            "pickup_point": forms.TextInput(
                attrs={
                    "class": "ride-search-input",
                    "placeholder": _("Pickup location"),
                    "autocomplete": "off",
                },
            ),
            "dropoff_point": forms.TextInput(
                attrs={
                    "class": "ride-search-input",
                    "placeholder": _("Destination"),
                    "autocomplete": "off",
                },
            ),
            "preferred_time": forms.TimeInput(
                attrs={
                    "class": "ride-search-input",
                    "type": "time",
                },
            ),
            "seats_requested": forms.NumberInput(
                attrs={
                    "class": "ride-search-input",
                    "min": "1",
                },
            ),
            "offered_price": forms.NumberInput(
                attrs={
                    "class": "ride-search-input",
                    "min": "1",
                    "step": "100",
                    "placeholder": _("Price in ₸"),
                },
            ),
            "trip_type": forms.Select(
                attrs={
                    "class": "ride-search-input",
                },
            ),
            "message": forms.Textarea(
                attrs={
                    "class": "ride-search-input",
                    "rows": 3,
                    "placeholder": (
                        _("Add a message for the driver")
                    ),
                },
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        if (
            self.instance.pk
            and self.instance.recurring_days
        ):
            self.initial["recurring_days"] = (
                self.instance.recurring_days.split(",")
            )

    def clean(self):
        cleaned_data = super().clean()

        pickup = cleaned_data.get("pickup_point")
        dropoff = cleaned_data.get("dropoff_point")
        trip_type = cleaned_data.get("trip_type")
        recurring_days = cleaned_data.get(
            "recurring_days"
        )

        if (
            pickup
            and dropoff
            and pickup.strip().lower()
            == dropoff.strip().lower()
        ):
            self.add_error(
                "dropoff_point",
                _("Pickup and drop-off must be different."),
            )

        if (
            trip_type == TRIP_RECURRING
            and not recurring_days
        ):
            self.add_error(
                "recurring_days",
                _("Select at least one recurring day."),
            )

        return cleaned_data

    def clean_seats_requested(self):
        seats_requested = self.cleaned_data[
            "seats_requested"
        ]

        if seats_requested < 1:
            raise forms.ValidationError(
                _("You must request at least one seat.")
            )

        return seats_requested

    def clean_offered_price(self):
        offered_price = self.cleaned_data[
            "offered_price"
        ]

        if offered_price <= 0:
            raise forms.ValidationError(
                _("The offered price must be greater than zero.")
            )

        return offered_price

    def save(self, commit=True):
        bid = super().save(commit=False)

        days = self.cleaned_data.get(
            "recurring_days",
            [],
        )

        if bid.trip_type == TRIP_RECURRING:
            bid.recurring_days = ",".join(days)
        else:
            bid.recurring_days = ""

        if commit:
            bid.save()

        return bid


def to_coordinate(value):
    return Decimal(str(value)).quantize(
        COORDINATE_STEP,
        rounding=ROUND_HALF_UP,
    )


# Whole sentences per point, so each language can phrase them.
POINT_MESSAGES = {
    "pickup point": (
        _("The pickup point must be inside Almaty."),
        _("Choose a pickup point on the map or type an address."),
    ),
    "destination": (
        _("The destination must be inside Almaty."),
        _("Choose a destination on the map or type an address."),
    ),
}


def resolve_point(form, prefix, label):
    """
    Turn a map pin (coordinates, optional name) or a typed
    address into a named point inside Almaty, adding a form
    error when that is not possible.
    """

    data = form.cleaned_data
    name_field = f"{prefix}_name"
    name = (data.get(name_field) or "").strip()
    latitude = data.get(f"{prefix}_lat")
    longitude = data.get(f"{prefix}_lng")

    if latitude is not None and longitude is not None:
        latitude = to_coordinate(latitude)
        longitude = to_coordinate(longitude)

        if not is_inside_almaty(latitude, longitude):
            form.add_error(
                name_field,
                POINT_MESSAGES[label][0],
            )
            return

        if not name:
            name = (
                reverse_geocode(latitude, longitude)
                or _("Pin on the map")
            )

    elif name:
        try:
            latitude, longitude = geocode_location(name)
        except GeocodingError as exc:
            form.add_error(name_field, str(exc))
            return

    else:
        form.add_error(
            name_field,
            POINT_MESSAGES[label][1],
        )
        return

    data[name_field] = name
    data[f"{prefix}_lat"] = latitude
    data[f"{prefix}_lng"] = longitude


class LiveBidForm(forms.Form):
    """
    An instant ride bid posted from the live map.

    Each point can be a map pin (coordinates, with an
    optional name) or a typed address that is
    geocoded on the server.
    """

    pickup_name = forms.CharField(
        max_length=255,
        required=False,
    )
    pickup_lat = forms.FloatField(required=False)
    pickup_lng = forms.FloatField(required=False)

    dropoff_name = forms.CharField(
        max_length=255,
        required=False,
    )
    dropoff_lat = forms.FloatField(required=False)
    dropoff_lng = forms.FloatField(required=False)

    seats_requested = forms.IntegerField(
        min_value=1,
        max_value=MAX_LIVE_SEATS,
        initial=1,
    )

    offered_price = forms.DecimalField(
        min_value=1,
        max_digits=8,
        decimal_places=2,
    )

    message = forms.CharField(
        max_length=500,
        required=False,
    )

    def clean(self):
        cleaned_data = super().clean()

        for prefix, label in (
            ("pickup", "pickup point"),
            ("dropoff", "destination"),
        ):
            self._resolve_point(prefix, label)

        if self.errors:
            return cleaned_data

        same_place = (
            cleaned_data["pickup_lat"]
            == cleaned_data["dropoff_lat"]
            and cleaned_data["pickup_lng"]
            == cleaned_data["dropoff_lng"]
        )

        if same_place:
            self.add_error(
                "dropoff_name",
                _("Pickup and destination must be different."),
            )

        return cleaned_data

    def _resolve_point(self, prefix, label):
        resolve_point(self, prefix, label)


class DriverOnlineForm(forms.Form):
    seats = forms.IntegerField(
        min_value=1,
        max_value=MAX_LIVE_SEATS,
    )

    car_brand = forms.CharField(
        max_length=100,
        required=False,
    )

    car_model = forms.CharField(
        max_length=100,
        required=False,
    )


class DriverDestinationForm(forms.Form):
    """Where an online driver is heading (pin or typed address)."""

    destination_name = forms.CharField(
        max_length=255,
        required=False,
    )
    destination_lat = forms.FloatField(required=False)
    destination_lng = forms.FloatField(required=False)

    def clean(self):
        cleaned_data = super().clean()
        resolve_point(self, "destination", "destination")
        return cleaned_data


class DriverLocationForm(forms.Form):
    latitude = forms.FloatField()
    longitude = forms.FloatField()
    heading = forms.FloatField(
        required=False,
        min_value=0,
        max_value=360,
    )

    def clean(self):
        cleaned_data = super().clean()

        if self.errors:
            return cleaned_data

        latitude = to_coordinate(cleaned_data["latitude"])
        longitude = to_coordinate(cleaned_data["longitude"])

        if not is_inside_almaty(latitude, longitude):
            raise forms.ValidationError(
                _("Your position is outside the Almaty service area.")
            )

        cleaned_data["latitude"] = latitude
        cleaned_data["longitude"] = longitude

        return cleaned_data
