/* jshint esversion: 11 */
/* global L, RideLive */

/**
 * Driver side of the live map: go online, share
 * the car position, see every client bid as a price
 * tag and pick one or several of them at once.
 */
document.addEventListener("DOMContentLoaded", function () {
    "use strict";

    const config = RideLive.readJson("live-config");

    if (!config || !document.getElementById("live-map")) {
        return;
    }

    const SEND_EVERY_MS = 4000;
    const HEARTBEAT_MS = 45000;

    const map = RideLive.createMap("live-map");
    const sheet = document.getElementById("live-sheet");
    const hint = document.getElementById("live-map-hint");
    const chip = document.getElementById("live-connection");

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

    const bids = new Map();
    const tripLayer = L.layerGroup().addTo(map);

    let online = Boolean(config.online);
    let seats = Number(config.seats) || 1;
    let trip = config.trip;
    let position = config.position;
    let heading = null;
    let selfMarker = null;
    let watchId = null;
    let hasGps = false;
    let lastSentAt = 0;
    let sendTimer = null;
    let heartbeatTimer = null;
    let connectionStatus = "connecting";
    let centered = false;

    RideLive.setupSheetHandle(sheet);

    function showHint(text) {
        hint.textContent = text;
        hint.hidden = !text;
    }

    function freeSeats() {
        return trip ? trip.free_seats : seats;
    }

    function updateChip() {
        if (!online) {
            chip.classList.remove("is-live");
            chip.classList.add("is-offline");
            chip.querySelector("[data-chip-text]").textContent = "Offline";
            return;
        }

        RideLive.setConnectionChip(chip, connectionStatus, {
            live: `Online · ${freeSeats()} free seat${
                freeSeats() === 1 ? "" : "s"
            }`,
            offline: "Reconnecting…",
            connecting: "Connecting…",
        });
    }

    // Own car position

    function drawSelf() {
        if (!position) {
            return;
        }

        const latLng = [position.lat, position.lng];

        if (selfMarker) {
            selfMarker.setLatLng(latLng);
            selfMarker.setIcon(RideLive.carIcon(heading, true));
        } else {
            selfMarker = L.marker(latLng, {
                icon: RideLive.carIcon(heading, true),
                keyboard: false,
                zIndexOffset: 500,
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
    }

    // Show the car (and the bids around it) the first
    // time we know where it is, unless a trip view
    // has already framed the map.
    function centerOnCarOnce() {
        if (centered || !position) {
            return;
        }

        centered = true;

        if (!trip || !trip.passengers.length) {
            map.setView([position.lat, position.lng], 15);
        }
    }

    function startTracking() {
        if (heartbeatTimer === null) {
            heartbeatTimer = window.setInterval(sendLocation, HEARTBEAT_MS);
        }

        if (!navigator.geolocation) {
            showHint("Tap the map to place your car.");
            return;
        }

        watchId = navigator.geolocation.watchPosition(
            function (gps) {
                hasGps = true;
                if (!trip) {
                    showHint("");
                }
                setPosition(
                    gps.coords.latitude,
                    gps.coords.longitude,
                    gps.coords.heading
                );
            },
            function () {
                hasGps = false;
                showHint(
                    "Location is off. Tap the map to place your car."
                );
            },
            { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 }
        );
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

    map.on("click", function (event) {
        if (online && !hasGps) {
            showHint("");
            setPosition(event.latlng.lat, event.latlng.lng, null);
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
                        ? "Waiting for your location…"
                        : "Go online to share your position."
                );
            }
        }
    );

    // Bids

    function sortedBids() {
        const list = Array.from(bids.values());

        if (position) {
            list.forEach(function (item) {
                item.distance = RideLive.distanceKm(
                    position,
                    item.data.pickup
                );
            });
            list.sort(function (a, b) {
                return a.distance - b.distance;
            });
        }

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
        item.marker.setIcon(RideLive.priceIcon(item.data, selected));
        item.marker.setZIndexOffset(selected ? 400 : 0);
        drawSelection(item);
    }

    function upsertBid(bid) {
        if (bid.passenger_id === config.user_id || bids.has(bid.id)) {
            return;
        }

        const marker = L.marker([bid.pickup.lat, bid.pickup.lng], {
            icon: RideLive.priceIcon(bid, false),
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
        renderBidList();
    }

    function bidRow(item) {
        const bid = item.data;
        const distance = item.distance === undefined
            ? ""
            : ` · ${item.distance.toFixed(1)} km away`;
        const note = bid.message
            ? ` · “${RideLive.escapeHtml(bid.message)}”`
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

        bidList.innerHTML = list.length
            ? list.map(bidRow).join("")
            : `
                <li class="live-empty">
                    No client bids right now. New bids appear
                    here and on the map as soon as they are posted.
                </li>
            `;

        const selected = selectedBids();
        selectAll.checked = list.length > 0 && selected.length === list.length;
        selectAll.indeterminate = (
            selected.length > 0 && selected.length < list.length
        );

        updatePickButton();
    }

    function updatePickButton() {
        const selected = selectedBids();
        const seatsNeeded = selected.reduce(function (sum, item) {
            return sum + Number(item.data.seats);
        }, 0);
        const total = selected.reduce(function (sum, item) {
            return sum + Number(item.data.price);
        }, 0);
        const free = freeSeats();

        pickError.textContent = "";

        if (!selected.length) {
            pickButton.disabled = true;
            pickButton.textContent = "Select clients on the map";
        } else if (seatsNeeded > free) {
            pickButton.disabled = true;
            pickButton.textContent = (
                `Needs ${seatsNeeded} seats · you have ${free} free`
            );
        } else {
            pickButton.disabled = false;
            pickButton.textContent = (
                `Pick ${selected.length} client${
                    selected.length === 1 ? "" : "s"
                } · ${RideLive.formatPrice(total)}`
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

    pickButton.addEventListener("click", async function () {
        const ids = selectedBids().map(function (item) {
            return item.data.id;
        });

        if (!ids.length) {
            return;
        }

        pickButton.disabled = true;
        pickButton.textContent = "Picking…";

        const result = await RideLive.postForm(config.urls.accept, {
            bid_ids: ids,
        });

        if (!result.ok) {
            await resync();
            renderBidList();
            pickError.textContent = RideLive.firstError(result);
            return;
        }

        result.data.accepted.concat(result.data.unavailable).forEach(
            removeBid
        );

        trip = result.data.trip;
        renderTrip();
        renderBidList();
        updateChip();

        if (result.data.unavailable.length) {
            pickError.textContent = (
                `${result.data.unavailable.length} of the selected `
                + "clients were already taken by another driver."
            );
        }
    });

    // Current trip

    function orderStops() {
        const passengers = trip ? trip.passengers : [];
        const pickups = passengers.map(function (bid, index) {
            return { bid, number: index + 1, point: bid.pickup };
        });
        const dropoffs = passengers.map(function (bid, index) {
            return { bid, number: index + 1, point: bid.dropoff };
        });
        const route = [];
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
                route.push(next.point);
                current = next.point;
            }
        });

        return { pickups, dropoffs, route };
    }

    async function drawTrip() {
        tripLayer.clearLayers();

        if (!trip || !trip.passengers.length) {
            return;
        }

        const { pickups, dropoffs, route } = orderStops();
        const bounds = L.latLngBounds([]);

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
                        + `${kind === "pickup" ? "pickup" : "drop-off"} `
                        + stop.point.name
                    )
                )
                .addTo(tripLayer);

            bounds.extend([stop.point.lat, stop.point.lng]);
        });

        const waypoints = position ? [position].concat(route) : route;
        const tripId = trip.id;
        const line = await RideLive.roadRoute(waypoints);

        if (!trip || trip.id !== tripId) {
            return;
        }

        L.polyline(line, {
            color: "#A30088",
            weight: 5,
            opacity: 0.85,
            interactive: false,
        }).addTo(tripLayer);

        if (position) {
            bounds.extend([position.lat, position.lng]);
        }

        if (bounds.isValid()) {
            map.fitBounds(bounds, { padding: [60, 60], maxZoom: 15 });
        }
    }

    function renderTrip() {
        if (!trip || !trip.passengers.length) {
            tripBox.hidden = true;
            tripBox.innerHTML = "";
            tripLayer.clearLayers();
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
                        Chat
                    </a>
                </li>
            `;
        }).join("");

        const total = trip.passengers.reduce(function (sum, bid) {
            return sum + Number(bid.price);
        }, 0);

        tripBox.innerHTML = `
            <div class="live-trip-card">
                <h2>Current trip</h2>
                <p class="live-muted">
                    ${trip.passengers.length} client${
                        trip.passengers.length === 1 ? "" : "s"
                    } · ${RideLive.escapeHtml(RideLive.formatPrice(total))}
                    · ${trip.free_seats} free seat${
                        trip.free_seats === 1 ? "" : "s"
                    } left
                </p>
                <ul class="live-trip-passengers">${rows}</ul>
                <div class="live-trip-actions">
                    <button
                        type="button"
                        class="live-secondary-btn"
                        data-trip-action="route"
                    >
                        Show route
                    </button>
                    <button
                        type="button"
                        class="live-secondary-btn"
                        data-trip-action="finish"
                    >
                        Finish trip
                    </button>
                </div>
            </div>
        `;
        tripBox.hidden = false;

        drawTrip();
    }

    tripBox.addEventListener("click", async function (event) {
        const action = event.target.dataset.tripAction;

        if (action === "route") {
            drawTrip();
        }

        if (action === "finish") {
            if (!window.confirm("Finish this trip for all clients?")) {
                return;
            }

            const result = await RideLive.postForm(config.urls.finish, {});

            if (!result.ok) {
                pickError.textContent = RideLive.firstError(result);
                return;
            }

            trip = null;
            renderTrip();
            renderBidList();
            updateChip();
        }
    });

    // Online / offline

    function showOnline() {
        onlineForm.hidden = online;
        onlineFooter.hidden = online;
        onlinePanel.hidden = !online;
        pickFooter.hidden = !online;
        sheet.classList.remove("is-collapsed");
        updateChip();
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
        renderBidList();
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
            stopTracking();
            clearBids();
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

        renderBidList();
    }

    function handleEvent(event) {
        if (!online) {
            return;
        }

        switch (event.type) {
        case "bid.new":
            upsertBid(event.bid);
            renderBidList();
            break;
        case "bid.removed":
            removeBid(event.bid_id);
            renderBidList();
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
    centerOnCarOnce();
    renderTrip();
    renderBidList();

    if (online) {
        startTracking();
        sendLocation();
    }
});
