/* jshint esversion: 11 */
/* global L */

/**
 * Passenger tracking map: pickup, destination and,
 * while the driver is online, their car moving
 * towards the pickup point with a live ETA.
 */
document.addEventListener("DOMContentLoaded", () => {
    const mapElement = document.getElementById(
        "ride-tracking-map"
    );

    const mapDataElement = document.getElementById(
        "ride-tracking-map-data"
    );

    if (!mapElement || !mapDataElement || typeof L === "undefined") {
        return;
    }

    const mapData = JSON.parse(mapDataElement.textContent);

    if (!mapData) {
        return;
    }

    const POLL_MS = 5000;

    const startCoordinates = [
        mapData.start_latitude,
        mapData.start_longitude,
    ];

    const destinationCoordinates = [
        mapData.destination_latitude,
        mapData.destination_longitude,
    ];

    const map = L.map("ride-tracking-map", {
        zoomControl: false,
    });

    if (!mapElement.dataset.tileUrl) {
        mapElement.dataset.tileUrl = (
            "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        );
    }

    window.TwoHobbyBasemap.addTo(map, mapElement);

    L.control.zoom({
        position: "topright",
    }).addTo(map);

    const pickupIcon = L.divIcon({
        className: "tracking-marker-wrapper",
        html: `
            <span class="tracking-marker tracking-marker-pickup"></span>
        `,
        iconSize: [24, 24],
        iconAnchor: [12, 12],
    });

    const destinationIcon = L.divIcon({
        className: "tracking-marker-wrapper",
        html: `
            <span class="tracking-marker tracking-marker-destination"></span>
        `,
        iconSize: [24, 24],
        iconAnchor: [12, 12],
    });

    function carIcon(heading) {
        const rotation = Number.isFinite(Number(heading))
            ? Number(heading)
            : 0;

        return L.divIcon({
            className: "tracking-marker-wrapper",
            html: `
                <span class="tracking-car"
                    style="display:block;width:34px;height:34px;
                    transform:rotate(${rotation}deg);
                    filter:drop-shadow(0 3px 4px rgb(0 0 0 / 35%))">
                    <svg viewBox="0 0 40 40" width="34" height="34"
                        aria-hidden="true">
                        <rect x="11" y="4" width="18" height="32" rx="6"
                            fill="#A30088"/>
                        <rect x="13.5" y="10" width="13" height="6" rx="2"
                            fill="#9fd3ff"/>
                        <rect x="13.5" y="25" width="13" height="5" rx="2"
                            fill="#9fd3ff" opacity=".8"/>
                    </svg>
                </span>
            `,
            iconSize: [34, 34],
            iconAnchor: [17, 17],
        });
    }

    L.marker(startCoordinates, {
        icon: pickupIcon,
    })
        .addTo(map)
        .bindPopup(L.Util.template("{name}", {
            name: mapData.start_name.replace(/</g, "&lt;"),
        }));

    L.marker(destinationCoordinates, {
        icon: destinationIcon,
    })
        .addTo(map)
        .bindPopup(L.Util.template("{name}", {
            name: mapData.destination_name.replace(/</g, "&lt;"),
        }));

    const routeLine = L.polyline(
        [
            startCoordinates,
            destinationCoordinates,
        ],
        {
            color: "#111111",
            weight: 6,
            opacity: 1,
        }
    ).addTo(map);

    map.fitBounds(routeLine.getBounds(), {
        padding: [50, 50],
    });

    // Replace the straight line with the road route
    // from our own Almaty router when it is available.
    window.TwoHobbyBasemap.roadRoute(mapElement, [
        { lat: startCoordinates[0], lng: startCoordinates[1] },
        {
            lat: destinationCoordinates[0],
            lng: destinationCoordinates[1],
        },
    ]).then((route) => {
        if (route) {
            routeLine.setLatLngs(route.coordinates);
        }
    });

    const etaBox = document.getElementById("tracking-eta");
    const etaValue = document.getElementById("tracking-eta-minutes");

    let carMarker = null;
    let framed = false;

    async function pollDriver() {
        if (!mapData.driver_location_url) {
            return;
        }

        try {
            const response = await fetch(mapData.driver_location_url, {
                credentials: "same-origin",
            });
            const data = await response.json();

            if (!data.online) {
                if (carMarker) {
                    map.removeLayer(carMarker);
                    carMarker = null;
                }
                if (etaBox) {
                    etaBox.hidden = true;
                }
                return;
            }

            const position = [data.lat, data.lng];

            if (carMarker) {
                carMarker.setLatLng(position);
                carMarker.setIcon(carIcon(data.heading));
            } else {
                carMarker = L.marker(position, {
                    icon: carIcon(data.heading),
                    zIndexOffset: 500,
                }).addTo(map);
            }

            if (!framed) {
                framed = true;
                map.fitBounds(
                    routeLine.getBounds().extend(position),
                    { padding: [50, 50] }
                );
            }

            if (etaBox && etaValue && data.eta_minutes) {
                etaValue.textContent = data.eta_minutes;
                etaBox.hidden = false;
            }
        } catch (error) {
            console.warn("Could not load driver position:", error);
        }
    }

    pollDriver();
    window.setInterval(pollDriver, POLL_MS);
});
