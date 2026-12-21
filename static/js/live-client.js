/* jshint esversion: 11 */
/* global L, RideLive, gettext, ngettext, interpolate */

/**
 * Client side of the live map: see cars nearby,
 * drop pickup and destination pins, post a price
 * bid and wait for a driver to pick it.
 */
document.addEventListener("DOMContentLoaded", function () {
    "use strict";

    const config = RideLive.readJson("live-config");

    if (!config || !document.getElementById("live-map")) {
        return;
    }

    const CAR_STALE_MS = 150000;

    const map = RideLive.createMap("live-map");
    const sheet = document.getElementById("live-sheet");
    const hint = document.getElementById("live-map-hint");
    const chip = document.getElementById("live-connection");

    const form = document.getElementById("live-bid-form");
    const submitButton = document.getElementById("live-submit-bid");
    const bidError = document.getElementById("live-bid-error");
    const bidFooter = document.getElementById("live-bid-footer");
    const waitingPanel = document.getElementById("live-waiting");
    const acceptedPanel = document.getElementById("live-accepted");
    const acceptedFooter = document.getElementById("live-accepted-footer");
    const cancelButton = document.getElementById("live-cancel-bid");
    const cancelError = document.getElementById("live-cancel-error");

    const nameInputs = {
        pickup: document.getElementById("live-pickup-name"),
        dropoff: document.getElementById("live-dropoff-name"),
    };
    const defaultPlaceholders = {
        pickup: nameInputs.pickup.placeholder,
        dropoff: nameInputs.dropoff.placeholder,
    };

    const points = { pickup: null, dropoff: null };
    const pointMarkers = { pickup: null, dropoff: null };
    const cars = new Map();

    let activePoint = "pickup";
    let activeBid = config.active_bid;
    let routeLine = null;
    let reloading = false;

    RideLive.setupSheetHandle(sheet);

    // Pins

    function showHint(text) {
        hint.textContent = text;
        hint.hidden = !text;
    }

    function setActivePoint(kind) {
        activePoint = kind;

        document.querySelectorAll(".live-route-row").forEach(function (row) {
            row.classList.toggle("is-active", row.dataset.point === kind);
        });

        if (!activeBid) {
            showHint(
                kind === "pickup"
                    ? gettext("Tap the map to set your pickup point")
                    : gettext("Tap the map to set your destination")
            );
        }
    }

    function drawRoute() {
        if (routeLine) {
            map.removeLayer(routeLine);
            routeLine = null;
        }

        if (points.pickup && points.dropoff) {
            routeLine = L.polyline(
                [
                    [points.pickup.lat, points.pickup.lng],
                    [points.dropoff.lat, points.dropoff.lng],
                ],
                {
                    color: "#111",
                    weight: 4,
                    opacity: 0.7,
                    dashArray: "8, 8",
                    interactive: false,
                }
            ).addTo(map);
        }
    }

    function setPoint(kind, latLng, options) {
        const settings = options || {};

        points[kind] = { lat: latLng.lat, lng: latLng.lng };

        if (pointMarkers[kind]) {
            pointMarkers[kind].setLatLng(latLng);
        } else {
            pointMarkers[kind] = L.marker(latLng, {
                icon: RideLive.pinIcon(kind),
                draggable: !activeBid,
                keyboard: false,
            }).addTo(map);

            pointMarkers[kind].on("dragend", function (event) {
                const position = event.target.getLatLng();
                points[kind] = { lat: position.lat, lng: position.lng };
                drawRoute();
            });
        }

        if (!settings.keepName) {
            nameInputs[kind].value = "";
            nameInputs[kind].placeholder = (
                kind === "pickup"
                    ? gettext("Pickup pinned on the map")
                    : gettext("Destination pinned on the map")
            );
        }

        drawRoute();

        if (!settings.keepActive && kind === "pickup" && !points.dropoff) {
            setActivePoint("dropoff");
        } else if (!settings.keepActive) {
            showHint("");
        }
    }

    function clearPoint(kind) {
        points[kind] = null;

        if (pointMarkers[kind]) {
            map.removeLayer(pointMarkers[kind]);
            pointMarkers[kind] = null;
        }

        nameInputs[kind].placeholder = defaultPlaceholders[kind];
        drawRoute();
    }

    function setPinsDraggable(draggable) {
        Object.values(pointMarkers).forEach(function (marker) {
            if (marker && marker.dragging) {
                if (draggable) {
                    marker.dragging.enable();
                } else {
                    marker.dragging.disable();
                }
            }
        });
    }

    map.on("click", function (event) {
        if (activeBid) {
            return;
        }

        setPoint(activePoint, event.latlng);
    });

    document.querySelectorAll("[data-pin]").forEach(function (button) {
        button.addEventListener("click", function () {
            setActivePoint(button.dataset.pin);
        });
    });

    Object.entries(nameInputs).forEach(function ([kind, input]) {
        input.addEventListener("focus", function () {
            setActivePoint(kind);
        });

        // Typing an address replaces the pin: the
        // server geocodes the text instead.
        input.addEventListener("input", function () {
            if (input.value.trim() && points[kind]) {
                clearPoint(kind);
            }
        });
    });

    function locatePickup(silent) {
        if (!navigator.geolocation) {
            if (!silent) {
                showHint(gettext("Location is not available on this device."));
            }
            return;
        }

        navigator.geolocation.getCurrentPosition(
            function (position) {
                if (activeBid) {
                    return;
                }

                const latLng = L.latLng(
                    position.coords.latitude,
                    position.coords.longitude
                );

                setPoint("pickup", latLng);
                map.setView(latLng, 15);
            },
            function () {
                if (!silent) {
                    showHint(
                        gettext(
                            "Could not get your location. "
                            + "Tap the map to set your pickup point."
                        )
                    );
                }
            },
            { enableHighAccuracy: true, timeout: 10000 }
        );
    }

    document.getElementById("live-locate").addEventListener(
        "click",
        function () {
            if (activeBid) {
                if (points.pickup) {
                    map.setView([points.pickup.lat, points.pickup.lng], 15);
                }
                return;
            }

            locatePickup(false);
        }
    );

    // Cars

    function carLabel(driver) {
        return RideLive.escapeHtml(
            `${driver.car || gettext("Car")} · ${interpolate(
                ngettext(
                    "%(count)s free seat",
                    "%(count)s free seats",
                    driver.free_seats
                ),
                { count: driver.free_seats },
                true
            )}`
        );
    }

    function upsertCar(driver) {
        const latLng = [driver.lat, driver.lng];
        const existing = cars.get(driver.driver_id);

        if (existing) {
            existing.marker.setLatLng(latLng);
            existing.marker.setIcon(RideLive.carIcon(driver.heading));
            existing.marker.setTooltipContent(carLabel(driver));
            existing.data = driver;
            existing.seenAt = Date.now();
        } else {
            const marker = L.marker(latLng, {
                icon: RideLive.carIcon(driver.heading),
                keyboard: false,
                zIndexOffset: -100,
            }).addTo(map);

            marker.bindTooltip(carLabel(driver));

            cars.set(driver.driver_id, {
                marker,
                data: driver,
                seenAt: Date.now(),
            });
        }

        updateCarCount();
    }

    function removeCar(driverId) {
        const car = cars.get(driverId);

        if (car) {
            map.removeLayer(car.marker);
            cars.delete(driverId);
            updateCarCount();
        }
    }

    function updateCarCount() {
        document.getElementById("live-waiting-cars").textContent = cars.size;
    }

    window.setInterval(function () {
        const now = Date.now();

        cars.forEach(function (car, driverId) {
            if (now - car.seenAt > CAR_STALE_MS) {
                removeCar(driverId);
            }
        });
    }, 30000);

    // Panels

    function showPanel(name) {
        form.hidden = name !== "compose";
        bidFooter.hidden = name !== "compose";
        waitingPanel.hidden = name !== "waiting";
        acceptedPanel.hidden = name !== "accepted";
        acceptedFooter.hidden = name !== "accepted";
        sheet.classList.remove("is-collapsed");
    }

    function showWaiting(bid) {
        activeBid = bid;

        setPoint("pickup", L.latLng(bid.pickup.lat, bid.pickup.lng), {
            keepName: true,
            keepActive: true,
        });
        setPoint("dropoff", L.latLng(bid.dropoff.lat, bid.dropoff.lng), {
            keepName: true,
            keepActive: true,
        });
        setPinsDraggable(false);
        showHint("");

        document.getElementById("live-waiting-route").textContent = (
            `${bid.pickup.name} → ${bid.dropoff.name}`
        );
        document.getElementById("live-waiting-price").textContent = (
            RideLive.formatPrice(bid.price)
        );
        document.getElementById("live-waiting-seats").textContent = bid.seats;
        cancelError.textContent = "";

        showPanel("waiting");

        map.fitBounds(
            L.latLngBounds([
                [bid.pickup.lat, bid.pickup.lng],
                [bid.dropoff.lat, bid.dropoff.lng],
            ]),
            { padding: [60, 60], maxZoom: 15 }
        );
    }

    function showCompose() {
        activeBid = null;
        setPinsDraggable(true);
        showPanel("compose");
        setActivePoint(points.pickup ? "dropoff" : "pickup");
    }

    function showAccepted(event) {
        activeBid = null;

        document.getElementById("live-accepted-text").textContent = (
            interpolate(
                gettext("%(driver)s accepted your offer."),
                {
                    driver: `${event.driver_name}${
                        event.car ? ` · ${event.car}` : ""
                    }`,
                },
                true
            )
        );
        document.getElementById("live-track-link").href = event.tracking_url;

        showPanel("accepted");
        showHint("");
    }

    // Actions

    form.addEventListener("submit", async function (event) {
        event.preventDefault();
        bidError.textContent = "";

        const fields = {
            pickup_name: nameInputs.pickup.value.trim(),
            dropoff_name: nameInputs.dropoff.value.trim(),
            seats_requested: form.elements.seats_requested.value,
            offered_price: form.elements.offered_price.value,
            message: form.elements.message.value.trim(),
        };

        ["pickup", "dropoff"].forEach(function (kind) {
            if (points[kind]) {
                fields[`${kind}_lat`] = points[kind].lat.toFixed(6);
                fields[`${kind}_lng`] = points[kind].lng.toFixed(6);
            }
        });

        if (!points.pickup && !fields.pickup_name) {
            bidError.textContent = gettext("Set your pickup point first.");
            setActivePoint("pickup");
            return;
        }

        if (!points.dropoff && !fields.dropoff_name) {
            bidError.textContent = gettext("Set your destination.");
            setActivePoint("dropoff");
            return;
        }

        if (!fields.offered_price) {
            bidError.textContent = gettext("Enter the price you offer.");
            form.elements.offered_price.focus();
            return;
        }

        submitButton.disabled = true;
        submitButton.textContent = gettext("Sending…");

        const result = await RideLive.postForm(
            config.urls.create_bid,
            fields
        );

        submitButton.disabled = false;
        submitButton.textContent = gettext("Offer your price");

        if (!result.ok) {
            bidError.textContent = RideLive.firstError(result);
            return;
        }

        showWaiting(result.data.bid);
    });

    cancelButton.addEventListener("click", async function () {
        if (!activeBid) {
            return;
        }

        cancelButton.disabled = true;

        const result = await RideLive.postForm(
            config.urls.cancel_bid.replace("/0/", `/${activeBid.id}/`),
            {}
        );

        cancelButton.disabled = false;

        if (!result.ok) {
            cancelError.textContent = RideLive.firstError(result);

            if (result.status === 409) {
                // A driver picked it a moment ago.
                window.location.reload();
            }
            return;
        }

        showCompose();
    });

    // Live updates

    async function resync() {
        const result = await RideLive.getJson(config.urls.state);

        if (!result.ok) {
            return;
        }

        const seen = new Set();

        result.data.drivers.forEach(function (driver) {
            seen.add(driver.driver_id);
            upsertCar(driver);
        });

        Array.from(cars.keys()).forEach(function (driverId) {
            if (!seen.has(driverId)) {
                removeCar(driverId);
            }
        });

        // Our bid left the map while we were not
        // listening: it was picked or expired.
        if (activeBid && !reloading) {
            const stillOpen = result.data.bids.some(function (bid) {
                return bid.id === activeBid.id;
            });

            if (!stillOpen) {
                reloading = true;
                window.location.reload();
            }
        }
    }

    function handleEvent(event) {
        switch (event.type) {
        case "driver.update":
            if (event.driver.driver_id !== config.user_id) {
                upsertCar(event.driver);
            }
            break;
        case "driver.offline":
            removeCar(event.driver_id);
            break;
        case "bid.accepted":
            if (activeBid && event.bid_id === activeBid.id) {
                showAccepted(event);
            }
            break;
        default:
            break;
        }
    }

    RideLive.connectLive({
        onEvent: handleEvent,
        onResync: resync,
        onStatus: function (status) {
            RideLive.setConnectionChip(chip, status, {
                live: gettext("Live"),
                offline: gettext("Reconnecting…"),
                connecting: gettext("Connecting…"),
            });
        },
    });

    if (activeBid) {
        showWaiting(activeBid);
    } else {
        showCompose();
        locatePickup(true);
    }
});
