/* jshint esversion: 11 */
/* global L */

/**
 * Shared helpers for the RideBody live map pages.
 * Exposes window.RideLive.
 */
(function () {
    "use strict";

    const ALMATY_CENTER = [43.238949, 76.889709];
    const ALMATY_BOUNDS = [
        [43.05, 76.65],
        [43.40, 77.20],
    ];
    const DEFAULT_TILE_URL = (
        "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    );
    const DEFAULT_ATTRIBUTION = "&copy; OpenStreetMap contributors";

    function escapeHtml(value) {
        const element = document.createElement("div");
        element.textContent = String(value ?? "");
        return element.innerHTML;
    }

    function formatPrice(value) {
        const number = Number(value);

        if (!Number.isFinite(number)) {
            return `${value} ₸`;
        }

        return `${number.toLocaleString("ru-RU", {
            maximumFractionDigits: 0,
        })} ₸`;
    }

    function readJson(elementId) {
        const element = document.getElementById(elementId);

        if (!element) {
            return null;
        }

        try {
            return JSON.parse(element.textContent);
        } catch (error) {
            console.error("Could not read page data:", error);
            return null;
        }
    }

    function csrfToken() {
        const input = document.querySelector(
            "input[name=csrfmiddlewaretoken]"
        );
        return input ? input.value : "";
    }

    async function request(url, options) {
        try {
            const response = await fetch(url, {
                credentials: "same-origin",
                headers: {
                    "X-CSRFToken": csrfToken(),
                    "X-Requested-With": "XMLHttpRequest",
                },
                ...options,
            });

            let data = {};

            try {
                data = await response.json();
            } catch (error) {
                data = {};
            }

            return {
                ok: response.ok && data.ok !== false,
                status: response.status,
                data,
            };
        } catch (error) {
            return {
                ok: false,
                status: 0,
                data: {
                    message: "No connection. Please try again.",
                },
            };
        }
    }

    function postForm(url, fields) {
        const body = new FormData();

        Object.entries(fields || {}).forEach(function ([key, value]) {
            if (Array.isArray(value)) {
                value.forEach(function (item) {
                    body.append(key, item);
                });
            } else if (value !== null && value !== undefined) {
                body.append(key, value);
            }
        });

        return request(url, { method: "POST", body });
    }

    function getJson(url) {
        return request(url, { method: "GET" });
    }

    function firstError(result) {
        const data = result.data || {};
        const errors = data.errors || {};

        for (const messages of Object.values(errors)) {
            if (messages && messages.length) {
                return messages[0];
            }
        }

        return data.message || "Something went wrong.";
    }

    function createMap(elementId) {
        const element = document.getElementById(elementId);

        const map = L.map(elementId, {
            zoomControl: false,
            minZoom: 10,
            maxZoom: 18,
            maxBounds: L.latLngBounds(ALMATY_BOUNDS).pad(0.1),
            maxBoundsViscosity: 0.8,
        }).setView(ALMATY_CENTER, 13);

        L.control.zoom({ position: "topright" }).addTo(map);

        const tileUrl = element.dataset.tileUrl || DEFAULT_TILE_URL;
        const attribution = (
            element.dataset.tileAttribution || DEFAULT_ATTRIBUTION
        );

        L.tileLayer(tileUrl, {
            minZoom: 10,
            maxZoom: 18,
            attribution,
        }).addTo(map);

        window.setTimeout(function () {
            map.invalidateSize();
        }, 200);

        // Keep tiles and pins right when the bottom
        // sheet grows, shrinks or collapses.
        if (window.ResizeObserver) {
            new ResizeObserver(function () {
                map.invalidateSize({ pan: false });
            }).observe(element);
        }

        return map;
    }

    const CAR_SVG = `
        <svg viewBox="0 0 40 40" aria-hidden="true">
            <rect class="live-car-body" x="11" y="4" width="18"
                rx="6" height="32" fill="#111"/>
            <rect x="13.5" y="10" width="13" height="6" rx="2"
                fill="#9fd3ff"/>
            <rect x="13.5" y="25" width="13" height="5" rx="2"
                fill="#9fd3ff" opacity=".8"/>
            <rect x="12" y="4" width="4" height="3" rx="1"
                fill="#ffe08a"/>
            <rect x="24" y="4" width="4" height="3" rx="1"
                fill="#ffe08a"/>
        </svg>
    `;

    function carIcon(heading, isSelf) {
        const rotation = Number.isFinite(Number(heading))
            ? Number(heading)
            : 0;

        return L.divIcon({
            className: "live-marker",
            html: `
                <span class="live-car${isSelf ? " live-car--self" : ""}"
                    style="transform: rotate(${rotation}deg)">
                    ${CAR_SVG}
                </span>
            `,
            iconSize: [34, 34],
            iconAnchor: [17, 17],
        });
    }

    function pinIcon(kind, label) {
        const numbered = label !== undefined && label !== null;

        return L.divIcon({
            className: "live-marker",
            html: `
                <span class="live-pin live-pin--${kind}${
                    numbered ? " live-pin--numbered" : ""
                }">${numbered ? escapeHtml(label) : ""}</span>
            `,
            iconSize: numbered ? [28, 28] : [22, 22],
            iconAnchor: numbered ? [14, 14] : [11, 11],
        });
    }

    function priceIcon(bid, selected) {
        return L.divIcon({
            className: "live-marker",
            html: `
                <span class="live-price-tag${selected ? " is-selected" : ""}">
                    ${escapeHtml(formatPrice(bid.price))}
                    <small>· ${escapeHtml(bid.seats)}👤</small>
                </span>
            `,
            iconSize: null,
            iconAnchor: [0, 0],
        });
    }

    function distanceKm(a, b) {
        const toRad = function (value) {
            return (value * Math.PI) / 180;
        };
        const dLat = toRad(b.lat - a.lat);
        const dLng = toRad(b.lng - a.lng);
        const h = (
            Math.sin(dLat / 2) ** 2
            + Math.cos(toRad(a.lat))
            * Math.cos(toRad(b.lat))
            * Math.sin(dLng / 2) ** 2
        );

        return 6371 * 2 * Math.asin(Math.sqrt(h));
    }

    function bearing(from, to) {
        const toRad = function (value) {
            return (value * Math.PI) / 180;
        };
        const y = Math.sin(toRad(to.lng - from.lng)) * Math.cos(toRad(to.lat));
        const x = (
            Math.cos(toRad(from.lat)) * Math.sin(toRad(to.lat))
            - Math.sin(toRad(from.lat))
            * Math.cos(toRad(to.lat))
            * Math.cos(toRad(to.lng - from.lng))
        );

        return ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
    }

    /**
     * Road route through the given points from the
     * public OSRM demo server, falling back to
     * straight lines when it is unavailable.
     */
    async function roadRoute(points) {
        if (points.length < 2) {
            return points.map(function (point) {
                return [point.lat, point.lng];
            });
        }

        const coordinates = points
            .map(function (point) {
                return `${point.lng},${point.lat}`;
            })
            .join(";");

        try {
            const response = await fetch(
                "https://router.project-osrm.org/route/v1/driving/"
                + coordinates
                + "?overview=full&geometries=geojson&steps=false"
            );
            const data = await response.json();

            if (data.code === "Ok" && data.routes && data.routes[0]) {
                return data.routes[0].geometry.coordinates.map(
                    function (pair) {
                        return [pair[1], pair[0]];
                    }
                );
            }
        } catch (error) {
            console.warn("Road route unavailable:", error);
        }

        return points.map(function (point) {
            return [point.lat, point.lng];
        });
    }

    /**
     * Live event stream with automatic reconnect.
     * While the socket is down, onResync is polled so
     * the map keeps updating.
     */
    function connectLive(handlers) {
        const scheme = window.location.protocol === "https:"
            ? "wss"
            : "ws";
        const url = `${scheme}://${window.location.host}/ws/rides/live/`;
        const pollMs = 10000;

        let socket = null;
        let retryMs = 1000;
        let pollTimer = null;
        let stopped = false;

        function setStatus(status) {
            if (handlers.onStatus) {
                handlers.onStatus(status);
            }
        }

        function startPolling() {
            if (pollTimer) {
                return;
            }

            pollTimer = window.setInterval(function () {
                handlers.onResync();
            }, pollMs);
        }

        function stopPolling() {
            window.clearInterval(pollTimer);
            pollTimer = null;
        }

        function open() {
            if (stopped) {
                return;
            }

            try {
                socket = new WebSocket(url);
            } catch (error) {
                setStatus("offline");
                startPolling();
                return;
            }

            socket.addEventListener("open", function () {
                retryMs = 1000;
                stopPolling();
                setStatus("live");
                handlers.onResync();
            });

            socket.addEventListener("message", function (event) {
                try {
                    handlers.onEvent(JSON.parse(event.data));
                } catch (error) {
                    console.error("Bad live event:", error);
                }
            });

            socket.addEventListener("close", function () {
                setStatus("offline");
                startPolling();

                if (!stopped) {
                    window.setTimeout(open, retryMs);
                    retryMs = Math.min(retryMs * 2, 30000);
                }
            });
        }

        handlers.onResync();
        open();

        return {
            stop: function () {
                stopped = true;
                stopPolling();

                if (socket) {
                    socket.close();
                }
            },
        };
    }

    function setupSheetHandle(sheet) {
        const handle = sheet.querySelector(".live-sheet-handle");

        if (!handle) {
            return;
        }

        handle.addEventListener("click", function () {
            const collapsed = sheet.classList.toggle("is-collapsed");
            handle.setAttribute("aria-expanded", String(!collapsed));
        });
    }

    function setConnectionChip(chip, status, labels) {
        if (!chip) {
            return;
        }

        chip.classList.toggle("is-live", status === "live");
        chip.classList.toggle("is-offline", status === "offline");

        const text = chip.querySelector("[data-chip-text]");

        if (text) {
            text.textContent = labels[status] || labels.connecting;
        }
    }

    window.RideLive = {
        escapeHtml,
        formatPrice,
        readJson,
        postForm,
        getJson,
        firstError,
        createMap,
        carIcon,
        pinIcon,
        priceIcon,
        distanceKm,
        bearing,
        roadRoute,
        connectLive,
        setupSheetHandle,
        setConnectionChip,
    };
}());
