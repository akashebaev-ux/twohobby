"""
Serve the self-hosted Almaty base map.

The map is one PMTiles file; the browser reads only
the parts it needs with HTTP Range requests, so this
view answers those with 206 Partial Content.
"""

import os
import re

from django.conf import settings
from django.http import (
    FileResponse,
    Http404,
    HttpResponse,
)
from django.urls import reverse
from django.views.decorators.http import require_http_methods


RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
CACHE_SECONDS = 60 * 60 * 24


def basemap_path():
    return settings.RIDE_MAP_PMTILES_FILE


def pmtiles_url():
    """URL of the base map, or "" when none is available."""

    if settings.RIDE_MAP_PMTILES_URL:
        return settings.RIDE_MAP_PMTILES_URL

    if os.path.isfile(basemap_path()):
        return reverse("basemap")

    return ""


def ride_map(request):
    """Template context processor."""

    return {
        "ride_map_pmtiles_url": pmtiles_url(),
        "ride_route_url": reverse("rides:road_route"),
    }


def _with_headers(response, size, etag):
    response["Accept-Ranges"] = "bytes"
    response["Cache-Control"] = f"public, max-age={CACHE_SECONDS}"
    response["ETag"] = etag
    response["Content-Type"] = "application/octet-stream"
    return response


@require_http_methods(["GET", "HEAD"])
def basemap(request):
    path = basemap_path()

    try:
        stat = os.stat(path)
    except OSError:
        raise Http404("No base map is installed.")

    size = stat.st_size
    etag = f'"{int(stat.st_mtime)}-{size}"'
    header = request.headers.get("Range", "")
    match = RANGE_RE.match(header.strip())

    if not match or not any(match.groups()):
        response = FileResponse(open(path, "rb"))
        response["Content-Length"] = str(size)
        return _with_headers(response, size, etag)

    first, last = match.groups()

    if first == "":
        # Suffix range: the last N bytes.
        start = max(size - int(last), 0)
        end = size - 1
    else:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1

    if start >= size or start > end:
        response = HttpResponse(status=416)
        response["Content-Range"] = f"bytes */{size}"
        return _with_headers(response, size, etag)

    length = end - start + 1

    with open(path, "rb") as handle:
        handle.seek(start)
        data = handle.read(length)

    response = HttpResponse(data, status=206)
    response["Content-Range"] = f"bytes {start}-{end}/{size}"
    response["Content-Length"] = str(length)
    return _with_headers(response, size, etag)
