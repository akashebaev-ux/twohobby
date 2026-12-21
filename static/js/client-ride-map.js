/* jshint esversion: 11 */
/* global L, gettext, interpolate */

document.addEventListener("DOMContentLoaded", () => {
    const mapElement = document.getElementById("client-ride-map");

    if (!mapElement || typeof L === "undefined") {
        return;
    }

    const tileUrl = (
        mapElement.dataset.tileUrl
        || "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    );
    const tileAttribution = (
        mapElement.dataset.tileAttribution
        || "&copy; OpenStreetMap contributors"
    );

    const almatyCoordinates = [43.238949, 76.889709];

    const map = L.map("client-ride-map", {
        center: almatyCoordinates,
        zoom: 12,
        zoomControl: true,
    });

    mapElement.dataset.tileUrl = tileUrl;
    mapElement.dataset.tileAttribution = tileAttribution;
    window.TwoHobbyBasemap.addTo(map, mapElement);

    L.control.scale({
        imperial: false,
        position: "bottomright",
    }).addTo(map);

    const dataElement = document.getElementById("client-ride-map-data");
    let rides = [];

    try {
        rides = dataElement ? JSON.parse(dataElement.textContent) : [];
    } catch (error) {
        console.error("Could not parse ride map data:", error);
    }

    function escapeHtml(value) {
        const element = document.createElement("div");
        element.textContent = String(value ?? "");
        return element.innerHTML;
    }

    function markerIcon(kind) {
        return L.divIcon({
            className: "ride-map-marker-wrapper",
            html: `
                <span class="ride-map-marker ride-map-marker--${kind}"
                    aria-hidden="true"></span>
            `,
            iconSize: [24, 24],
            iconAnchor: [12, 12],
            popupAnchor: [0, -14],
        });
    }

    const bounds = L.latLngBounds([]);

    rides.forEach((ride) => {
        const start = [ride.start_latitude, ride.start_longitude];
        const destination = [
            ride.destination_latitude,
            ride.destination_longitude,
        ];
        const departure = new Date(ride.departure_time);
        const popup = `
            <strong>
                ${escapeHtml(ride.start_name)}
                →
                ${escapeHtml(ride.destination_name)}
            </strong>
            <p>
                ${gettext("Departure:")}
                ${escapeHtml(
                    Number.isNaN(departure.getTime())
                        ? ride.departure_time
                        : departure.toLocaleString()
                )}
            </p>
            <p>${gettext("Remaining seats:")} ${escapeHtml(ride.remaining_seats)}</p>
            <a href="${escapeHtml(ride.detail_url)}">${gettext("View ride")}</a>
        `;

        L.marker(start, { icon: markerIcon("pickup") })
            .addTo(map)
            .bindPopup(popup);
        L.marker(destination, { icon: markerIcon("destination") })
            .addTo(map)
            .bindPopup(popup);
        L.polyline([start, destination], {
            color: "#171717",
            weight: 5,
            opacity: 0.6,
            dashArray: "10, 8",
        })
            .addTo(map)
            .bindPopup(popup);

        bounds.extend(start);
        bounds.extend(destination);
    });

    if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 });
    }
});
