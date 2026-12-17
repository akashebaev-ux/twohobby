# RideBody Base Map

## Overview

RideBody draws its maps with Leaflet on top of **our own Almaty base
map**. No third-party tile server or CDN is needed at runtime:

- `maps/almaty.pmtiles`: OpenStreetMap data for Almaty, cut from the
  Protomaps daily build and stored as one [PMTiles](https://docs.protomaps.com/pmtiles/) file.
- `/maps/almaty.pmtiles`: served by the app itself (`rides/basemap.py`),
  answering the browser's HTTP Range requests so only the visible part
  of the map is downloaded.
- `static/vendor/protomaps-leaflet/`: draws the map in the browser, in a
  light or dark style that follows the site theme.
- `static/vendor/leaflet/`: Leaflet itself, served from our static files
  instead of unpkg.
- `static/js/basemap.js`: the one place every map page adds the base map.

## Rebuilding the map

Rebuild every few months so new streets and buildings appear.

1. Install the `pmtiles` command-line tool:
   https://github.com/protomaps/go-pmtiles/releases
2. Pick the latest build name from
   https://build-metadata.protomaps.dev/builds.json (for example
   `20261217.pmtiles`).
3. Cut out Almaty (the same bounding box the maps are limited to):

   ```
   pmtiles extract https://build.protomaps.com/20261217.pmtiles \
       maps/almaty.pmtiles \
       --bbox=76.65,43.05,77.20,43.40 \
       --maxzoom=15
   ```

4. Commit `maps/almaty.pmtiles` and deploy.

## Hosting elsewhere

To serve the file from S3, a CDN or another host instead, upload it
and set:

```
RIDE_MAP_PMTILES_URL=https://your-cdn.example.com/almaty.pmtiles
```

The host must allow HTTP Range requests (and CORS for this site's
origin if it is on another domain).

## Fallback

If no map file exists and `RIDE_MAP_PMTILES_URL` is empty, the maps
fall back to the raster tile URL in `RIDE_MAP_TILE_URL`
(attribution: `RIDE_MAP_TILE_ATTRIBUTION`).

## Attribution

Map data © OpenStreetMap contributors (ODbL). The attribution is shown
in the corner of every map and must stay there.
