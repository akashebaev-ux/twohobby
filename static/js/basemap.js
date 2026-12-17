/* jshint esversion: 11 */
/* global L, protomapsL */

/**
 * TwoHobby base map.
 *
 * Draws our own Almaty map from a self-hosted PMTiles
 * file (OpenStreetMap data, rendered in the browser),
 * so no third-party tile server is needed. Falls back
 * to a raster tile URL only when no map file is set.
 *
 * Usage: TwoHobbyBasemap.addTo(map, mapElement)
 */
(function () {
    "use strict";

    const ATTRIBUTION = (
        '&copy; <a href="https://openstreetmap.org/copyright">'
        + "OpenStreetMap</a> contributors"
    );

    // Our extract has detail up to zoom 15; closer
    // zooms reuse that data.
    const MAX_DATA_ZOOM = 15;

    function isDark() {
        return document.body.classList.contains("dark-mode");
    }

    function vectorLayer(url) {
        return protomapsL.leafletLayer({
            url,
            flavor: isDark() ? "dark" : "light",
            lang: "ru",
            maxDataZoom: MAX_DATA_ZOOM,
            attribution: ATTRIBUTION,
        });
    }

    function addTo(map, element) {
        const pmtilesUrl = element.dataset.pmtilesUrl;

        if (pmtilesUrl && window.protomapsL) {
            let layer = vectorLayer(pmtilesUrl).addTo(map);
            let dark = isDark();

            // Redraw in the matching style when the
            // theme toggle switches light/dark mode.
            new MutationObserver(function () {
                if (isDark() === dark) {
                    return;
                }

                dark = isDark();
                map.removeLayer(layer);
                layer = vectorLayer(pmtilesUrl).addTo(map);
            }).observe(document.body, {
                attributes: true,
                attributeFilter: ["class"],
            });

            return layer;
        }

        const tileUrl = element.dataset.tileUrl;

        if (!tileUrl) {
            console.error("No map source is configured.");
            return null;
        }

        return L.tileLayer(tileUrl, {
            maxZoom: 19,
            attribution: element.dataset.tileAttribution || ATTRIBUTION,
        }).addTo(map);
    }

    /**
     * Fastest driving route through [{lat, lng}, ...] from our own
     * Almaty router. Resolves to {coordinates: [[lat, lng], ...],
     * distance_m, duration_s}, or null if it is unavailable.
     */
    async function roadRoute(element, points) {
        const url = element && element.dataset.routeUrl;

        if (!url || points.length < 2) {
            return null;
        }

        const query = points
            .map(function (point) {
                return `${Number(point.lat).toFixed(6)},`
                    + `${Number(point.lng).toFixed(6)}`;
            })
            .join(";");

        try {
            const response = await fetch(
                `${url}?points=${encodeURIComponent(query)}`,
                { credentials: "same-origin" }
            );
            const data = await response.json();

            if (response.ok && data.ok) {
                return data;
            }
        } catch (error) {
            console.warn("Road route unavailable:", error);
        }

        return null;
    }

    window.TwoHobbyBasemap = { addTo, roadRoute };
}());
