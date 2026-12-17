"""
Build the Almaty road network used by our own router.

Downloads drivable roads from OpenStreetMap (Overpass API), or reads a
saved Overpass JSON file, and writes a compact graph to
maps/almaty-roads.json.gz. See docs/map-tiles.md.
"""

import gzip
import json
import math
import re
import time

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


# Public Overpass servers, tried in order (they are often busy).
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)

# south, west, north, east: the same area the maps are limited to.
ALMATY_BBOX = (43.05, 76.65, 43.40, 77.20)

# Typical driving speeds in the city (km/h), not legal limits, so
# the fastest route matches real traffic better.
ROAD_SPEEDS = {
    "motorway": 80,
    "trunk": 60,
    "primary": 45,
    "secondary": 40,
    "tertiary": 35,
    "unclassified": 30,
    "residential": 25,
    "living_street": 10,
    "service": 15,
    "motorway_link": 50,
    "trunk_link": 40,
    "primary_link": 35,
    "secondary_link": 30,
    "tertiary_link": 30,
}

SKIPPED_SERVICE = {
    "parking_aisle",
    "driveway",
    "drive-through",
    "emergency_access",
}

NO_ACCESS = {"no", "private"}

# Edge direction flags.
BOTH_WAYS = 0
FORWARD_ONLY = 1

COORD_SCALE = 1_000_000


def overpass_query():
    south, west, north, east = ALMATY_BBOX
    types = "|".join(ROAD_SPEEDS)
    return (
        "[out:json][timeout:300];"
        f'way["highway"~"^({types})$"]'
        f"({south},{west},{north},{east});"
        "out body;>;out skel qt;"
    )


def haversine_m(lat_a, lng_a, lat_b, lng_b):
    lat_a, lng_a, lat_b, lng_b = map(
        math.radians, (lat_a, lng_a, lat_b, lng_b)
    )
    h = (
        math.sin((lat_b - lat_a) / 2) ** 2
        + math.cos(lat_a)
        * math.cos(lat_b)
        * math.sin((lng_b - lng_a) / 2) ** 2
    )
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


def road_speed(tags):
    speed = ROAD_SPEEDS[tags["highway"]]
    match = re.match(r"^\s*(\d+)", tags.get("maxspeed", ""))

    if match:
        # Never assume faster than the posted limit.
        speed = min(speed, int(match.group(1)))

    return max(speed, 5)


def direction(tags):
    """Return (drivable, reverse) for a way's one-way tags."""

    oneway = tags.get("oneway", "").lower()

    if oneway == "-1":
        return FORWARD_ONLY, True

    if oneway in ("yes", "true", "1"):
        return FORWARD_ONLY, False

    if oneway != "no" and (
        tags.get("junction") in ("roundabout", "circular")
        or tags["highway"] == "motorway"
    ):
        return FORWARD_ONLY, False

    return BOTH_WAYS, False


def is_drivable(tags):
    if tags.get("highway") not in ROAD_SPEEDS:
        return False

    if tags.get("area") == "yes":
        return False

    if tags.get("service") in SKIPPED_SERVICE:
        return False

    if (
        tags.get("access") in NO_ACCESS
        or tags.get("motor_vehicle") in NO_ACCESS
        or tags.get("motorcar") in NO_ACCESS
    ) and tags.get("motor_vehicle") != "yes":
        return False

    return True


def largest_strongly_connected(node_count, segments):
    """Largest strongly connected set of nodes (iterative Kosaraju)."""

    forward = [[] for _ in range(node_count)]
    backward = [[] for _ in range(node_count)]

    for u, v, flag, *_ in segments:
        forward[u].append(v)
        backward[v].append(u)

        if flag == BOTH_WAYS:
            forward[v].append(u)
            backward[u].append(v)

    order = []
    seen = [False] * node_count

    for root in range(node_count):
        if seen[root]:
            continue

        seen[root] = True
        stack = [(root, iter(forward[root]))]

        while stack:
            node, children = stack[-1]

            for child in children:
                if not seen[child]:
                    seen[child] = True
                    stack.append((child, iter(forward[child])))
                    break
            else:
                stack.pop()
                order.append(node)

    component = [-1] * node_count
    best_id, best_size, current = -1, 0, 0

    for root in reversed(order):
        if component[root] != -1:
            continue

        size = 0
        stack = [root]
        component[root] = current

        while stack:
            node = stack.pop()
            size += 1

            for child in backward[node]:
                if component[child] == -1:
                    component[child] = current
                    stack.append(child)

        if size > best_size:
            best_id, best_size = current, size

        current += 1

    return {
        node for node in range(node_count) if component[node] == best_id
    }


def build_graph(elements):
    coords = {}
    ways = []

    for element in elements:
        if element["type"] == "node":
            coords[element["id"]] = (element["lat"], element["lon"])
        elif element["type"] == "way" and is_drivable(
            element.get("tags", {})
        ):
            ways.append(element)

    # Nodes shared by several ways, and way ends, become graph
    # nodes; the points in between only shape the drawn line.
    usage = {}

    for way in ways:
        for node_id in way["nodes"]:
            usage[node_id] = usage.get(node_id, 0) + 1

    graph_nodes = {}
    segments = []

    def graph_index(node_id):
        if node_id not in graph_nodes:
            graph_nodes[node_id] = len(graph_nodes)
        return graph_nodes[node_id]

    for way in ways:
        tags = way["tags"]
        flag, reverse = direction(tags)
        speed = road_speed(tags)
        node_ids = [n for n in way["nodes"] if n in coords]

        if reverse:
            node_ids.reverse()

        if len(node_ids) < 2:
            continue

        start = 0

        for position in range(1, len(node_ids)):
            node_id = node_ids[position]
            is_last = position == len(node_ids) - 1

            if not (is_last or usage[node_id] > 1):
                continue

            piece = node_ids[start:position + 1]
            length = sum(
                haversine_m(*coords[a], *coords[b])
                for a, b in zip(piece, piece[1:])
            )

            if piece[0] != piece[-1] and length > 0:
                segments.append(
                    (
                        graph_index(piece[0]),
                        graph_index(piece[-1]),
                        flag,
                        round(length),
                        speed,
                        piece[1:-1],
                    )
                )

            start = position

    # Keep only the largest network in which every junction can
    # reach every other one, respecting one-way streets, so a pin
    # never snaps to a road you cannot drive out of.
    main = largest_strongly_connected(len(graph_nodes), segments)

    ids_by_index = {index: node_id for node_id, index in graph_nodes.items()}
    kept = {}

    def kept_index(index):
        if index not in kept:
            kept[index] = len(kept)
        return kept[index]

    def scaled(node_id):
        lat, lng = coords[node_id]
        return [round(lat * COORD_SCALE), round(lng * COORD_SCALE)]

    edges = []

    for u, v, flag, length, speed, shape in segments:
        if u not in main or v not in main:
            continue

        geometry = []

        for node_id in shape:
            geometry.extend(scaled(node_id))

        edges.append(
            [kept_index(u), kept_index(v), flag, length, speed, geometry]
        )

    nodes = [None] * len(kept)

    for index, new_index in kept.items():
        nodes[new_index] = scaled(ids_by_index[index])

    return {
        "version": 1,
        "scale": COORD_SCALE,
        "nodes": [value for pair in nodes for value in pair],
        "edges": edges,
    }


class Command(BaseCommand):
    help = (
        "Download Almaty's drivable roads from OpenStreetMap and "
        "build the road graph used for routing."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--input",
            help="Read a saved Overpass JSON file instead of downloading.",
        )
        parser.add_argument(
            "--save",
            help="Also save the raw Overpass download to this file.",
        )
        parser.add_argument(
            "--output",
            default=settings.RIDE_ROAD_GRAPH_FILE,
            help="Where to write the graph.",
        )

    def download(self):
        errors = []

        # Busy servers answer at once with 502/504/429 and ask
        # clients to retry with growing waits.
        for attempt, wait in enumerate((0, 15, 30, 60)):
            if wait:
                self.stdout.write(f"Servers busy, retrying in {wait}s…")
                time.sleep(wait)

            for url in OVERPASS_URLS:
                self.stdout.write(f"Downloading roads from {url} …")

                try:
                    response = requests.post(
                        url,
                        data={"data": overpass_query()},
                        headers={
                            "User-Agent": settings.GEOCODING_USER_AGENT,
                        },
                        timeout=360,
                    )
                    response.raise_for_status()
                    data = response.json()
                except (requests.RequestException, ValueError) as exc:
                    errors.append(f"{url}: {exc}")
                    continue

                if data.get("elements"):
                    return data

                errors.append(f"{url}: no roads returned")

        raise CommandError("Download failed. " + " | ".join(errors))

    def handle(self, *args, **options):
        if options["input"]:
            with open(options["input"], encoding="utf-8") as handle:
                data = json.load(handle)
        else:
            data = self.download()

            if options["save"]:
                with open(options["save"], "w", encoding="utf-8") as raw:
                    json.dump(data, raw)

        graph = build_graph(data["elements"])

        with gzip.open(options["output"], "wt", encoding="utf-8") as out:
            json.dump(graph, out, separators=(",", ":"))

        self.stdout.write(
            self.style.SUCCESS(
                f"Wrote {len(graph['nodes']) // 2} junctions and "
                f"{len(graph['edges'])} road segments to "
                f"{options['output']}."
            )
        )
