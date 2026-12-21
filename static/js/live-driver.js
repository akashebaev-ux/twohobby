/* jshint esversion: 11 */
/* global L, RideLive, gettext, ngettext, interpolate */

/**
 * Driver side of the live map: go online, share the car
 * position, set a destination and see the road route to it,
 * see every client bid as a price tag, and pick one, several,
 * or everyone along the route (by hand or automatically).
 */
document.addEventListener("DOMContentLoaded", function () {
    "use strict";

    const config = RideLive.readJson("live-config");

    if (!config || !document.getElementById("live-map")) {
        return;
    }

    const SEND_EVERY_MS = 4000;
    const HEARTBEAT_MS = 45000;
    // A fix this much rougher than a recent good one is ignored.
    const ROUGH_FIX_FACTOR = 3;
    const GOOD_FIX_MAX_AGE_MS = 60000;
    const APPROXIMATE_ACCURACY_M = 300;
    // Bids whose pickup and drop-off are this close to the
    // route count as "on my route".
    const ROUTE_CORRIDOR_M = 500;
    const ROUTE_REFRESH_MOVE_M = 300;
    const ROUTE_REFRESH_MIN_MS = 20000;
    const NEARBY_BIDS_KM = 8;
    const FAR_ZOOM = 14;
    const AUTO_PICK_KEY = "ridebody-auto-pick";

    const mapElement = document.getElementById("live-map");
    const map = RideLive.createMap("live-map");
    const sheet = document.getElementById("live-sheet");
    const summary = document.getElementById("live-sheet-summary");
    const hint = document.getElementById("live-map-hint");
    const chip = document.getElementById("live-connection");
    const useGpsButton = document.getElementById("live-use-gps");
    const fitBidsButton = document.getElementById("live-fit-bids");

    const onlineForm = document.getElementById("live-online-form");
    const onlineError = document.getElementById("live-online-error");
    const onlineFooter = document.getElementById("live-online-footer");
    const goOnlineButton = document.getElementById("live-go-online");
    const onlinePanel = document.getElementById("live-online-panel");
    const pickFooter = document.getElementById("live-pick-footer");
    const pickButton = document.getElementById("live-pick");
    const pickError = document.getElementById("live-pick-error");
    const bidList = document.getElementById("live-bid-list");
    const bidCount = document.getElementById("live-bid-count");
    const selectAll = document.getElementById("live-select-all");
    const tripBox = document.getElementById("live-trip");

    const destinationForm = document.getElementById("live-destination-form");
    const destinationInput = document.getElementById("live-destination-name");
    const destinationPin = document.getElementById("live-destination-pin");
    const destinationClear = document.getElementById("live-destination-clear");
    const destinationError = document.getElementById("live-destination-error");
    const routeInfo = document.getElementById("live-route-info");
    const routeActions = document.getElementById("live-route-actions");
    const autoPickInput = document.getElementById("live-auto-pick");

    const bids = new Map();
    const tripLayer = L.layerGroup().addTo(map);
    const routeLayer = L.layerGroup().addTo(map);

    let online = Boolean(config.online);
    let seats = Number(config.seats) || 1;
    let trip = config.trip;
    let destination = config.destination;
    let destinationMarker = null;
    let position = config.position;
    let heading = null;
    let selfMarker = null;
    let accuracyCircle = null;
    let goodFix = null;
    let manualLocation = false;
    let choosingDestination = false;
    let watchId = null;
    let hasGps = false;
    let lastSentAt = 0;
    let sendTimer = null;
    let heartbeatTimer = null;
    let connectionStatus = "connecting";
    let centered = false;
    let framedBids = false;
    let picking = false;

    let route = null;
    let routeFrom = null;
    let routeAt = 0;
    let routeRequest = 0;
    let routeCandidates = [];
    const autoTried = new Set();

    RideLive.setupSheetHandle(sheet);
    autoPickInput.checked = localStorage.getItem(AUTO_PICK_KEY) === "1";

    function showHint(text) {
        hint.textContent = text;
        hint.hidden = !text;
    }

    function freeSeats() {
        return trip ? trip.free_seats : seats;
    }

    // Fill a translated text with values: fill("To %(place)s", {place}).
    function fill(text, values) {
        return interpolate(text, values, true);
    }

    function countText(text, count) {
        return fill(text, { count });
    }

    function updateChip() {
        if (!online) {
            chip.classList.remove("is-live");
            chip.classList.add("is-offline");
            chip.querySelector("[data-chip-text]").textContent = gettext("Offline");
            return;
        }

        RideLive.setConnectionChip(chip, connectionStatus, {
            live: `${gettext("Online")} · ${countText(ngettext("%(count)s free seat", "%(count)s free seats", freeSeats()), freeSeats())}`,
            offline: gettext("Reconnecting…"),
            connecting: gettext("Connecting…"),
        });
    }

    function updateSummary() {
        if (!online) {
            summary.hidden = true;
            return;
        }

        const parts = [
            countText(ngettext("%(count)s bid", "%(count)s bids", bids.size), bids.size),
        ];

        if (route && destination) {
            parts.push(countText(
                gettext("%(count)s on your route"),
                routeCandidates.length
            ));
        }

        if (trip && trip.passengers.length) {
            parts.push(countText(
                ngettext("%(count)s client in car", "%(count)s clients in car", trip.passengers.length),
                trip.passengers.length
            ));
        }

        summary.textContent = parts.join(" · ");
        summary.hidden = false;
    }

    // Zoomed out: compact price tags so more bids fit.
    function updateZoomClass() {
        mapElement.classList.toggle("live-zoom-far", map.getZoom() < FAR_ZOOM);
    }

    map.on("zoomend", updateZoomClass);
    updateZoomClass();

    // Own car position

    function drawSelf() {
        if (!position) {
            return;
        }

        const latLng = [position.lat, position.lng];

        if (selfMarker) {
            selfMarker.setLatLng(latLng);
            selfMarker.setIcon(RideLive.carIcon(heading, true));
            return;
        }

        // Draggable so the driver can correct a wrong GPS fix.
        selfMarker = L.marker(latLng, {
            icon: RideLive.carIcon(heading, true),
            keyboard: false,
            draggable: true,
            zIndexOffset: 500,
            title: gettext("Your car: drag to correct your location"),
        }).addTo(map);

        selfMarker.on("dragend", function (event) {
            const spot = event.target.getLatLng();
            setManualLocation(spot.lat, spot.lng);
        });
    }

    function drawAccuracy(accuracy) {
        if (!position || manualLocation || !accuracy || accuracy < 30) {
            if (accuracyCircle) {
                map.removeLayer(accuracyCircle);
                accuracyCircle = null;
            }
            return;
        }

        const latLng = [position.lat, position.lng];

        if (accuracyCircle) {
            accuracyCircle.setLatLng(latLng).setRadius(accuracy);
        } else {
            accuracyCircle = L.circle(latLng, {
                radius: accuracy,
                color: "#A30088",
                weight: 1,
                fillOpacity: 0.08,
                interactive: false,
            }).addTo(map);
        }
    }

    async function sendLocation() {
        if (!online || !position) {
            return;
        }

        lastSentAt = Date.now();

        const result = await RideLive.postForm(config.urls.location, {
            latitude: position.lat.toFixed(6),
            longitude: position.lng.toFixed(6),
            heading: heading === null ? "" : Math.round(heading),
        });

        if (!result.ok && result.status === 400) {
            showHint(RideLive.firstError(result));
        }
    }

    function queueSend() {
        const wait = SEND_EVERY_MS - (Date.now() - lastSentAt);

        if (wait <= 0) {
            sendLocation();
            return;
        }

        if (!sendTimer) {
            sendTimer = window.setTimeout(function () {
                sendTimer = null;
                sendLocation();
            }, wait);
        }
    }

    function setPosition(lat, lng, gpsHeading) {
        const next = { lat, lng };

        if (Number.isFinite(gpsHeading)) {
            heading = gpsHeading;
        } else if (
            position
            && RideLive.distanceKm(position, next) > 0.01
        ) {
            heading = RideLive.bearing(position, next);
        }

        position = next;
        drawSelf();
        renderBidList();
        queueSend();
        centerOnCarOnce();
        maybeRefreshRoute();
    }

    function setManualLocation(lat, lng) {
        manualLocation = true;
        useGpsButton.hidden = false;
        drawAccuracy(null);
        showHint("");
        setPosition(lat, lng, null);
    }

    function onGps(gps) {
        hasGps = true;

        if (manualLocation) {
            return;
        }

        const accuracy = gps.coords.accuracy;
        const now = Date.now();

        // The first fixes are often rough Wi-Fi or cell guesses;
        // don't let them replace a recent precise one.
        if (
            goodFix
            && now - goodFix.at < GOOD_FIX_MAX_AGE_MS
            && accuracy > Math.max(goodFix.accuracy * ROUGH_FIX_FACTOR, 100)
        ) {
            return;
        }

        if (
            !goodFix
            || accuracy <= goodFix.accuracy
            || now - goodFix.at > 10000
        ) {
            goodFix = { accuracy, at: now };
        }

        setPosition(
            gps.coords.latitude,
            gps.coords.longitude,
            gps.coords.heading
        );
        drawAccuracy(accuracy);

        if (accuracy > APPROXIMATE_ACCURACY_M) {
            const size = accuracy >= 1000
                ? fill(gettext("%(km)s km"), { km: (accuracy / 1000).toFixed(1) })
                : fill(gettext("%(m)s m"), { m: Math.round(accuracy) });
            showHint(
                fill(
                    gettext(
                        "Your location is approximate (±%(size)s). "
                        + "Drag your car to where you are."
                    ),
                    { size }
                )
            );
        } else if (!choosingDestination) {
            showHint("");
        }
    }

    function onGpsError() {
        hasGps = false;

        if (!manualLocation) {
            showHint(gettext("Location is off. Tap the map to place your car."));
        }
    }

    const GPS_OPTIONS = {
        enableHighAccuracy: true,
        maximumAge: 0,
        timeout: 30000,
    };

    function startTracking() {
        if (heartbeatTimer === null) {
            heartbeatTimer = window.setInterval(sendLocation, HEARTBEAT_MS);
        }

        if (!navigator.geolocation) {
            showHint(gettext("Tap the map to place your car."));
            return;
        }

        if (watchId === null) {
            watchId = navigator.geolocation.watchPosition(
                onGps,
                onGpsError,
                GPS_OPTIONS
            );
        }
    }

    function stopTracking() {
        if (watchId !== null) {
            navigator.geolocation.clearWatch(watchId);
            watchId = null;
        }

        window.clearInterval(heartbeatTimer);
        heartbeatTimer = null;
        hasGps = false;
    }

    useGpsButton.addEventListener("click", function () {
        manualLocation = false;
        goodFix = null;
        useGpsButton.hidden = true;

        if (navigator.geolocation) {
            navigator.geolocation.getCurrentPosition(
                onGps,
                onGpsError,
                GPS_OPTIONS
            );
        }
    });

    // Show the car (and the bids around it) the first time we
    // know where it is, unless a trip view framed the map.
    function centerOnCarOnce() {
        if (centered || !position) {
            return;
        }

        centered = true;
        map.setView([position.lat, position.lng], 15);
        frameNearbyBids();
    }

    map.on("click", function (event) {
        if (choosingDestination) {
            choosingDestination = false;
            showHint("");
            saveDestination({
                destination_lat: event.latlng.lat.toFixed(6),
                destination_lng: event.latlng.lng.toFixed(6),
            });
            return;
        }

        if (online && (!hasGps || manualLocation)) {
            setManualLocation(event.latlng.lat, event.latlng.lng);
        }
    });

    document.getElementById("live-locate").addEventListener(
        "click",
        function () {
            if (position) {
                map.setView([position.lat, position.lng], 15);
            } else {
                showHint(
                    online
                        ? gettext("Waiting for your location…")
                        : gettext("Go online to share your position.")
                );
            }

            if (online && !manualLocation && navigator.geolocation) {
                navigator.geolocation.getCurrentPosition(
                    onGps,
                    onGpsError,
                    GPS_OPTIONS
                );
            }
        }
    );

    // Destination

    function drawDestination() {
        if (!destination) {
            if (destinationMarker) {
                map.removeLayer(destinationMarker);
                destinationMarker = null;
            }
            destinationClear.hidden = true;
            return;
        }

        const latLng = [destination.lat, destination.lng];

        if (destinationMarker) {
            destinationMarker.setLatLng(latLng);
        } else {
            destinationMarker = L.marker(latLng, {
                icon: RideLive.pinIcon("dropoff"),
                draggable: true,
                keyboard: false,
                zIndexOffset: 300,
                title: gettext("Your destination: drag to change"),
            }).addTo(map);

            destinationMarker.on("dragend", function (event) {
                const spot = event.target.getLatLng();
                saveDestination({
                    destination_lat: spot.lat.toFixed(6),
                    destination_lng: spot.lng.toFixed(6),
                });
            });
        }

        destinationMarker.unbindTooltip();
        destinationMarker.bindTooltip(RideLive.escapeHtml(destination.name));
        destinationInput.value = destination.name;
        destinationClear.hidden = false;
    }

    async function saveDestination(fields) {
        destinationError.textContent = "";

        const result = await RideLive.postForm(
            config.urls.destination,
            fields
        );

        if (!result.ok) {
            destinationError.textContent = RideLive.firstError(result);
            return;
        }

        destination = result.data.destination;

        if (!destination) {
            destinationInput.value = "";
        }

        drawDestination();
        refreshRoute(Boolean(destination));
    }

    destinationForm.addEventListener("submit", function (event) {
        event.preventDefault();

        const name = destinationInput.value.trim();

        if (name) {
            destinationInput.blur();
            saveDestination({ destination_name: name });
        }
    });

    destinationPin.addEventListener("click", function () {
        choosingDestination = true;
        sheet.classList.add("is-collapsed");
        showHint(gettext("Tap the map where you are going"));
    });

    destinationClear.addEventListener("click", function () {
        saveDestination({ clear: "1" });
    });

    // Route: car -> trip stops -> destination

    function orderStops() {
        const passengers = trip ? trip.passengers : [];
        const pickups = passengers.map(function (bid, index) {
            return { bid, number: index + 1, point: bid.pickup };
        });
        const dropoffs = passengers.map(function (bid, index) {
            return { bid, number: index + 1, point: bid.dropoff };
        });
        const stops = [];
        let current = position;

        // Nearest-neighbour: all pickups first, then drop-offs.
        [pickups, dropoffs].forEach(function (group) {
            const remaining = group.filter(function (stop) {
                return stop.point.lat !== null;
            });

            while (remaining.length) {
                let bestIndex = 0;

                if (current) {
                    remaining.forEach(function (stop, index) {
                        if (
                            RideLive.distanceKm(current, stop.point)
                            < RideLive.distanceKm(
                                current,
                                remaining[bestIndex].point
                            )
                        ) {
                            bestIndex = index;
                        }
                    });
                }

                const [next] = remaining.splice(bestIndex, 1);
                stops.push(next.point);
                current = next.point;
            }
        });

        return { pickups, dropoffs, stops };
    }

    function maybeRefreshRoute() {
        const wanted = destination || (trip && trip.passengers.length);

        if (!wanted) {
            return;
        }

        if (!route) {
            refreshRoute(false);
            return;
        }

        if (
            routeFrom
            && RideLive.distanceKm(routeFrom, position) * 1000
                > ROUTE_REFRESH_MOVE_M
            && Date.now() - routeAt > ROUTE_REFRESH_MIN_MS
        ) {
            refreshRoute(false);
        }
    }

    function clearRoute() {
        routeRequest += 1;
        route = null;
        routeLayer.clearLayers();
        routeInfo.textContent = "";
        routeActions.hidden = true;
        updateOnRouteMarks();
    }

    async function refreshRoute(frame) {
        const { stops } = orderStops();
        const waypoints = [];

        if (position) {
            waypoints.push(position);
        }

        waypoints.push(...stops);

        if (destination) {
            waypoints.push(destination);
        }

        if (!online || !position || waypoints.length < 2) {
            clearRoute();

            if (online && destination && !position) {
                routeInfo.textContent = (
                    gettext("Waiting for your location to plan the route…")
                );
            }
            return;
        }

        routeFrom = position;
        routeAt = Date.now();

        const requestId = ++routeRequest;
        const result = await window.TwoHobbyBasemap.roadRoute(
            mapElement,
            waypoints.slice(0, 12)
        );

        if (requestId !== routeRequest) {
            return;
        }

        const coordinates = result
            ? result.coordinates
            : waypoints.map(function (point) {
                return [point.lat, point.lng];
            });

        route = prepareRoute(coordinates);

        routeLayer.clearLayers();
        L.polyline(coordinates, {
            color: "#ffffff",
            weight: 9,
            opacity: 0.9,
            interactive: false,
        }).addTo(routeLayer);
        L.polyline(coordinates, {
            color: "#A30088",
            weight: 5,
            opacity: 0.95,
            interactive: false,
        }).addTo(routeLayer);

        if (result) {
            const target = destination
                ? fill(gettext("To %(place)s:"), { place: destination.name })
                : gettext("Trip:");
            routeInfo.textContent = (
                `${target} ` + fill(gettext("%(km)s km · %(minutes)s min"), {
                    km: (result.distance_m / 1000).toFixed(1),
                    minutes: Math.max(1, Math.round(result.duration_s / 60)),
                })
            );
        } else {
            routeInfo.textContent = (
                gettext("Road route unavailable; showing a direct line.")
            );
        }

        routeActions.hidden = !destination;

        if (frame) {
            map.fitBounds(L.latLngBounds(coordinates), {
                padding: [40, 40],
                maxZoom: 15,
            });
        }

        updateOnRouteMarks();
    }

    // Distances along the route, in a flat metre projection.
    function prepareRoute(coordinates) {
        const originLat = coordinates[0][0];
        const kx = 111320 * Math.cos((originLat * Math.PI) / 180);
        const ky = 110540;
        const points = coordinates.map(function (pair) {
            return { x: pair[1] * kx, y: pair[0] * ky };
        });
        const along = [0];

        for (let i = 1; i < points.length; i += 1) {
            along.push(
                along[i - 1]
                + Math.hypot(
                    points[i].x - points[i - 1].x,
                    points[i].y - points[i - 1].y
                )
            );
        }

        return { kx, ky, points, along };
    }

    // How far a point is from the route, and how far along it.
    function locateOnRoute(point) {
        const x = point.lng * route.kx;
        const y = point.lat * route.ky;
        let best = { distance: Infinity, along: 0 };

        for (let i = 1; i < route.points.length; i += 1) {
            const a = route.points[i - 1];
            const b = route.points[i];
            const dx = b.x - a.x;
            const dy = b.y - a.y;
            const lengthSquared = dx * dx + dy * dy;
            const t = lengthSquared
                ? Math.max(0, Math.min(
                    1,
                    ((x - a.x) * dx + (y - a.y) * dy) / lengthSquared
                ))
                : 0;
            const distance = Math.hypot(
                x - (a.x + t * dx),
                y - (a.y + t * dy)
            );

            if (distance < best.distance) {
                best = {
                    distance,
                    along: route.along[i - 1] + t * Math.sqrt(lengthSquared),
                };
            }
        }

        return best;
    }

    // Pickup and drop-off both near the route, in driving order.
    function routePosition(bid) {
        if (!route || !destination || bid.dropoff.lat === null) {
            return null;
        }

        const pickup = locateOnRoute(bid.pickup);
        const dropoff = locateOnRoute(bid.dropoff);

        if (
            pickup.distance <= ROUTE_CORRIDOR_M
            && dropoff.distance <= ROUTE_CORRIDOR_M
            && pickup.along < dropoff.along
        ) {
            return pickup.along;
        }

        return null;
    }

    function updateOnRouteMarks() {
        const candidates = [];

        bids.forEach(function (item) {
            const along = routePosition(item.data);
            const onRoute = along !== null;

            if (onRoute !== item.onRoute) {
                item.onRoute = onRoute;
                item.marker.setIcon(
                    RideLive.priceIcon(item.data, item.selected, onRoute)
                );
            }

            if (onRoute) {
                candidates.push({ item, along });
            }
        });

        candidates.sort(function (a, b) {
            return a.along - b.along;
        });

        routeCandidates = candidates.map(function (entry) {
            return entry.item;
        });

        renderBidList();
        maybeAutoPick();
    }

    // Everyone on the route, in pickup order, while seats last.
    function routePickPlan() {
        let free = freeSeats();
        const plan = [];

        routeCandidates.forEach(function (item) {
            const needed = Number(item.data.seats);

            if (needed <= free) {
                plan.push(item);
                free -= needed;
            }
        });

        return plan;
    }

    async function maybeAutoPick() {
        if (!autoPickInput.checked || !online || picking || !destination) {
            return;
        }

        const plan = routePickPlan().filter(function (item) {
            return !autoTried.has(item.data.id);
        });

        if (!plan.length) {
            return;
        }

        plan.forEach(function (item) {
            autoTried.add(item.data.id);
        });

        const accepted = await acceptBids(
            plan.map(function (item) {
                return item.data.id;
            })
        );

        if (accepted) {
            showHint(
                countText(
                    ngettext(
                        "Auto-picked %(count)s client on your route",
                        "Auto-picked %(count)s clients on your route",
                        accepted
                    ),
                    accepted
                )
            );
            window.setTimeout(function () {
                showHint("");
            }, 4000);
        }
    }

    autoPickInput.addEventListener("change", function () {
        localStorage.setItem(
            AUTO_PICK_KEY,
            autoPickInput.checked ? "1" : "0"
        );
        autoTried.clear();
        maybeAutoPick();
    });

    // Bids

    function sortedBids() {
        const list = Array.from(bids.values());

        list.forEach(function (item) {
            item.distance = position
                ? RideLive.distanceKm(position, item.data.pickup)
                : undefined;
        });

        list.sort(function (a, b) {
            if (a.onRoute !== b.onRoute) {
                return a.onRoute ? -1 : 1;
            }

            return (a.distance ?? 0) - (b.distance ?? 0);
        });

        return list;
    }

    function selectedBids() {
        return Array.from(bids.values()).filter(function (item) {
            return item.selected;
        });
    }

    function drawSelection(item) {
        if (item.extra) {
            map.removeLayer(item.extra);
            item.extra = null;
        }

        if (!item.selected || item.data.dropoff.lat === null) {
            return;
        }

        const pickup = [item.data.pickup.lat, item.data.pickup.lng];
        const dropoff = [item.data.dropoff.lat, item.data.dropoff.lng];

        item.extra = L.layerGroup([
            L.polyline([pickup, dropoff], {
                color: "#111",
                weight: 3,
                opacity: 0.6,
                dashArray: "6, 8",
                interactive: false,
            }),
            L.marker(dropoff, {
                icon: RideLive.pinIcon("dropoff"),
                interactive: false,
                keyboard: false,
            }),
        ]).addTo(map);
    }

    function setSelected(id, selected) {
        const item = bids.get(id);

        if (!item) {
            return;
        }

        item.selected = selected;
        item.marker.setIcon(
            RideLive.priceIcon(item.data, selected, item.onRoute)
        );
        item.marker.setZIndexOffset(selected ? 400 : 0);
        drawSelection(item);
    }

    function upsertBid(bid) {
        if (bid.passenger_id === config.user_id || bids.has(bid.id)) {
            return;
        }

        const marker = L.marker([bid.pickup.lat, bid.pickup.lng], {
            icon: RideLive.priceIcon(bid, false, false),
            keyboard: false,
            title: `${bid.pickup.name} → ${bid.dropoff.name}`,
        }).addTo(map);

        marker.on("click", function () {
            const item = bids.get(bid.id);
            setSelected(bid.id, !item.selected);
            renderBidList();
        });

        bids.set(bid.id, {
            data: bid,
            marker,
            selected: false,
            onRoute: false,
            extra: null,
        });
    }

    function removeBid(id) {
        const item = bids.get(id);

        if (!item) {
            return;
        }

        map.removeLayer(item.marker);

        if (item.extra) {
            map.removeLayer(item.extra);
        }

        bids.delete(id);
    }

    function clearBids() {
        Array.from(bids.keys()).forEach(removeBid);
        routeCandidates = [];
        renderBidList();
    }

    // Zoom out to show the bids around the car (or all of them).
    function frameBids(onlyNearby) {
        const bounds = L.latLngBounds([]);

        bids.forEach(function (item) {
            if (
                !onlyNearby
                || !position
                || RideLive.distanceKm(position, item.data.pickup)
                    <= NEARBY_BIDS_KM
            ) {
                bounds.extend([item.data.pickup.lat, item.data.pickup.lng]);
            }
        });

        if (!bounds.isValid()) {
            return false;
        }

        if (position) {
            bounds.extend([position.lat, position.lng]);
        }

        map.fitBounds(bounds, { padding: [50, 50], maxZoom: 15 });
        return true;
    }

    function frameNearbyBids() {
        if (
            framedBids
            || !online
            || !bids.size
            || (trip && trip.passengers.length)
        ) {
            return;
        }

        framedBids = frameBids(true);
    }

    fitBidsButton.addEventListener("click", function () {
        frameBids(false);
    });

    function bidRow(item) {
        const bid = item.data;
        const distance = item.distance === undefined
            ? ""
            : ` · ${fill(gettext("%(km)s km away"), { km: item.distance.toFixed(1) })}`;
        const note = bid.message
            ? ` · “${RideLive.escapeHtml(bid.message)}”`
            : "";
        const badge = item.onRoute
            ? `<span class="live-on-route-badge">${gettext("On your route")}</span>`
            : "";

        return `
            <li>
                <label class="live-bid${item.selected ? " is-selected" : ""}">
                    <input
                        type="checkbox"
                        data-bid-id="${bid.id}"
                        ${item.selected ? "checked" : ""}
                    >
                    <span>
                        <span class="live-bid-route">
                            ${RideLive.escapeHtml(bid.pickup.name)}
                            →
                            ${RideLive.escapeHtml(bid.dropoff.name)}
                            ${badge}
                        </span>
                        <span class="live-bid-meta">
                            ${RideLive.escapeHtml(bid.passenger_name)}
                            · ${RideLive.escapeHtml(bid.seats)}👤${distance}${note}
                        </span>
                    </span>
                    <span class="live-bid-price">
                        ${RideLive.escapeHtml(RideLive.formatPrice(bid.price))}
                    </span>
                </label>
            </li>
        `;
    }

    function renderBidList() {
        const list = sortedBids();

        bidCount.textContent = list.length ? `(${list.length})` : "";
        fitBidsButton.hidden = !online || !list.length;

        bidList.innerHTML = list.length
            ? list.map(bidRow).join("")
            : `
                <li class="live-empty">
                    ${gettext(
                        "No client bids right now. New bids appear "
                        + "here and on the map as soon as they are posted."
                    )}
                </li>
            `;

        const selected = selectedBids();
        selectAll.checked = list.length > 0 && selected.length === list.length;
        selectAll.indeterminate = (
            selected.length > 0 && selected.length < list.length
        );

        updatePickButton();
        updateSummary();
    }

    function sumPrices(items) {
        return items.reduce(function (sum, item) {
            return sum + Number(item.data.price);
        }, 0);
    }

    // With nothing selected by hand, the footer button offers to
    // pick everyone on the route, so it works with the panel folded.
    function updatePickButton() {
        const selected = selectedBids();
        const seatsNeeded = selected.reduce(function (sum, item) {
            return sum + Number(item.data.seats);
        }, 0);
        const free = freeSeats();

        pickButton.dataset.mode = "selected";

        if (!selected.length) {
            const plan = routePickPlan();

            if (plan.length) {
                pickButton.disabled = picking;
                pickButton.dataset.mode = "route";
                pickButton.textContent = (
                    countText(
                        ngettext(
                            "Pick %(count)s on my route",
                            "Pick all %(count)s on my route",
                            plan.length
                        ),
                        plan.length
                    ) + " · "
                    + RideLive.formatPrice(sumPrices(plan))
                );
            } else {
                pickButton.disabled = true;
                pickButton.textContent = destination
                    ? gettext("No bids on your route yet")
                    : gettext("Select clients on the map");
            }
        } else if (seatsNeeded > free) {
            pickButton.disabled = true;
            pickButton.textContent = (
                fill(
                    gettext("Needs %(needed)s seats · you have %(free)s free"),
                    { needed: seatsNeeded, free }
                )
            );
        } else {
            pickButton.disabled = picking;
            pickButton.textContent = (
                countText(
                    ngettext(
                        "Pick %(count)s client",
                        "Pick %(count)s clients",
                        selected.length
                    ),
                    selected.length
                ) + " · "
                + RideLive.formatPrice(sumPrices(selected))
            );
        }
    }

    bidList.addEventListener("change", function (event) {
        const id = Number(event.target.dataset.bidId);

        if (!id) {
            return;
        }

        setSelected(id, event.target.checked);
        renderBidList();

        const item = bids.get(id);

        if (event.target.checked && item) {
            map.panTo([item.data.pickup.lat, item.data.pickup.lng]);
        }
    });

    selectAll.addEventListener("change", function () {
        bids.forEach(function (item, id) {
            setSelected(id, selectAll.checked);
        });
        renderBidList();
    });

    // Returns how many clients were accepted.
    async function acceptBids(ids) {
        if (!ids.length || picking) {
            return 0;
        }

        picking = true;
        pickError.textContent = "";
        updatePickButton();

        const result = await RideLive.postForm(config.urls.accept, {
            bid_ids: ids,
        });

        picking = false;

        if (!result.ok) {
            pickError.textContent = RideLive.firstError(result);
            await resync();
            return 0;
        }

        result.data.accepted.concat(result.data.unavailable).forEach(
            removeBid
        );

        trip = result.data.trip;
        renderTrip();
        renderBidList();
        updateChip();
        refreshRoute(false);

        if (result.data.unavailable.length) {
            pickError.textContent = (
                countText(
                    ngettext(
                        "%(count)s of the selected clients was already taken by another driver.",
                        "%(count)s of the selected clients were already taken by another driver.",
                        result.data.unavailable.length
                    ),
                    result.data.unavailable.length
                )
            );
        }

        return result.data.accepted.length;
    }

    pickButton.addEventListener("click", function () {
        const items = pickButton.dataset.mode === "route"
            ? routePickPlan()
            : selectedBids();

        acceptBids(items.map(function (item) {
            return item.data.id;
        }));
    });

    // Current trip

    function drawTripStops() {
        tripLayer.clearLayers();

        if (!trip || !trip.passengers.length) {
            return;
        }

        const { pickups, dropoffs } = orderStops();

        pickups.concat(dropoffs).forEach(function (stop, index) {
            if (stop.point.lat === null) {
                return;
            }

            const kind = index < pickups.length ? "pickup" : "dropoff";

            L.marker([stop.point.lat, stop.point.lng], {
                icon: RideLive.pinIcon(kind, stop.number),
                keyboard: false,
            })
                .bindTooltip(
                    RideLive.escapeHtml(
                        `${stop.number}. ${stop.bid.passenger_name}: `
                        + `${kind === "pickup" ? gettext("pickup") : gettext("drop-off")} `
                        + stop.point.name
                    )
                )
                .addTo(tripLayer);
        });
    }

    function renderTrip() {
        if (!trip || !trip.passengers.length) {
            tripBox.hidden = true;
            tripBox.innerHTML = "";
            tripLayer.clearLayers();
            updateSummary();
            return;
        }

        const rows = trip.passengers.map(function (bid, index) {
            return `
                <li>
                    <span class="live-trip-number">${index + 1}</span>
                    <span>
                        <strong>${RideLive.escapeHtml(bid.passenger_name)}</strong>
                        · ${RideLive.escapeHtml(bid.seats)}👤
                        · ${RideLive.escapeHtml(RideLive.formatPrice(bid.price))}
                        <br>
                        <span class="live-muted">
                            ${RideLive.escapeHtml(bid.pickup.name)}
                            →
                            ${RideLive.escapeHtml(bid.dropoff.name)}
                        </span>
                    </span>
                    <a
                        class="live-inline-btn"
                        href="${RideLive.escapeHtml(bid.chat_url)}"
                    >
                        ${gettext("Chat")}
                    </a>
                </li>
            `;
        }).join("");

        const total = trip.passengers.reduce(function (sum, bid) {
            return sum + Number(bid.price);
        }, 0);

        tripBox.innerHTML = `
            <div class="live-trip-card">
                <h2>${gettext("Current trip")}</h2>
                <p class="live-muted">
                    ${countText(ngettext("%(count)s client", "%(count)s clients", trip.passengers.length), trip.passengers.length)}
                    · ${RideLive.escapeHtml(RideLive.formatPrice(total))}
                    · ${countText(ngettext("%(count)s free seat left", "%(count)s free seats left", trip.free_seats), trip.free_seats)}
                </p>
                <ul class="live-trip-passengers">${rows}</ul>
                <div class="live-trip-actions">
                    <button
                        type="button"
                        class="live-secondary-btn"
                        data-trip-action="route"
                    >
                        ${gettext("Show route")}
                    </button>
                    <button
                        type="button"
                        class="live-secondary-btn"
                        data-trip-action="finish"
                    >
                        ${gettext("Finish trip")}
                    </button>
                </div>
            </div>
        `;
        tripBox.hidden = false;

        drawTripStops();
        updateSummary();
    }

    tripBox.addEventListener("click", async function (event) {
        const action = event.target.dataset.tripAction;

        if (action === "route") {
            sheet.classList.add("is-collapsed");
            refreshRoute(true);
        }

        if (action === "finish") {
            if (!window.confirm(gettext("Finish this trip for all clients?"))) {
                return;
            }

            const result = await RideLive.postForm(config.urls.finish, {});

            if (!result.ok) {
                pickError.textContent = RideLive.firstError(result);
                return;
            }

            trip = null;
            autoTried.clear();
            renderTrip();
            renderBidList();
            updateChip();
            refreshRoute(false);
        }
    });

    // Online / offline

    function showOnline() {
        onlineForm.hidden = online;
        onlineFooter.hidden = online;
        onlinePanel.hidden = !online;
        pickFooter.hidden = !online;
        // Online: fold the panel so the map gets the screen.
        sheet.classList.toggle("is-collapsed", online);
        updateChip();
        updateSummary();
    }

    onlineForm.addEventListener("submit", async function (event) {
        event.preventDefault();
        onlineError.textContent = "";
        goOnlineButton.disabled = true;

        const result = await RideLive.postForm(config.urls.online, {
            seats: onlineForm.elements.seats.value,
            car_brand: onlineForm.elements.car_brand.value.trim(),
            car_model: onlineForm.elements.car_model.value.trim(),
        });

        goOnlineButton.disabled = false;

        if (!result.ok) {
            onlineError.textContent = RideLive.firstError(result);
            return;
        }

        online = true;
        seats = Number(onlineForm.elements.seats.value);
        trip = result.data.trip;

        showOnline();
        startTracking();
        renderTrip();
        await resync();
        refreshRoute(false);
    });

    document.getElementById("live-go-offline").addEventListener(
        "click",
        async function () {
            const result = await RideLive.postForm(config.urls.offline, {});

            if (!result.ok) {
                pickError.textContent = RideLive.firstError(result);
                return;
            }

            online = false;
            framedBids = false;
            stopTracking();
            clearBids();
            clearRoute();
            showHint("");
            showOnline();
        }
    );

    // Live updates

    async function resync() {
        if (!online) {
            return;
        }

        const result = await RideLive.getJson(config.urls.state);

        if (!result.ok) {
            return;
        }

        const open = new Set();

        result.data.bids.forEach(function (bid) {
            open.add(bid.id);
            upsertBid(bid);
        });

        Array.from(bids.keys()).forEach(function (id) {
            if (!open.has(id)) {
                removeBid(id);
            }
        });

        updateOnRouteMarks();
        frameNearbyBids();
    }

    function handleEvent(event) {
        if (!online) {
            return;
        }

        switch (event.type) {
        case "bid.new":
            upsertBid(event.bid);
            updateOnRouteMarks();
            break;
        case "bid.removed":
            removeBid(event.bid_id);
            updateOnRouteMarks();
            break;
        default:
            break;
        }
    }

    RideLive.connectLive({
        onEvent: handleEvent,
        onResync: resync,
        onStatus: function (status) {
            connectionStatus = status;
            updateChip();
        },
    });

    showOnline();
    drawSelf();
    drawDestination();
    centerOnCarOnce();
    renderTrip();
    renderBidList();

    if (online) {
        startTracking();
        sendLocation();
        refreshRoute(false);
    }
});
