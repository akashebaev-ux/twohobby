"""
Our own driving router for Almaty.

Loads the road graph built by `manage.py build_road_graph`
(maps/almaty-roads.json.gz) once per process, snaps points to the
nearest road junction and finds the fastest route with A*.
"""

import gzip
import heapq
from array import array
import json
import math
import threading
from functools import lru_cache

from django.conf import settings


GRID_SIZE = 0.004  # degrees, roughly 300-450 m
MAX_SNAP_RINGS = 6  # search up to ~2.5 km for a road
MAX_SPEED_MPS = 80 / 3.6  # fastest road, keeps A* admissible

_graph = None
_lock = threading.Lock()


class RoadGraph:
    def __init__(self, data):
        self.scale = scale = data["scale"]
        flat = data["nodes"]

        # Compact storage keeps the router at a few tens of MB.
        self.lat = array("d", (value / scale for value in flat[0::2]))
        self.lng = array("d", (value / scale for value in flat[1::2]))
        self.adjacency = [[] for _ in range(len(self.lat))]
        self.shapes = []

        for index, (u, v, flag, length, speed, shape) in enumerate(
            data["edges"]
        ):
            seconds = round(length / (speed / 3.6), 1)
            self.shapes.append(array("i", shape))
            self.adjacency[u].append((v, seconds, length, index, False))

            if flag == 0:
                self.adjacency[v].append((u, seconds, length, index, True))

        self.grid = {}

        for node, (lat, lng) in enumerate(zip(self.lat, self.lng)):
            self.grid.setdefault(self._cell(lat, lng), []).append(node)

    @staticmethod
    def _cell(lat, lng):
        return (int(lat // GRID_SIZE), int(lng // GRID_SIZE))

    def nearest_node(self, lat, lng):
        row, col = self._cell(lat, lng)
        best, best_distance = None, None

        for ring in range(MAX_SNAP_RINGS + 1):
            for d_row in range(-ring, ring + 1):
                for d_col in range(-ring, ring + 1):
                    if max(abs(d_row), abs(d_col)) != ring:
                        continue

                    for node in self.grid.get((row + d_row, col + d_col), ()):
                        distance = (
                            (self.lat[node] - lat) ** 2
                            + ((self.lng[node] - lng) * 0.73) ** 2
                        )

                        if best_distance is None or distance < best_distance:
                            best, best_distance = node, distance

            # A node found in this ring could still be beaten by one
            # just over the edge of the next ring.
            if best is not None and ring >= 1:
                return best

        return best

    def _heuristic(self, node, target):
        return distance_m(
            self.lat[node],
            self.lng[node],
            self.lat[target],
            self.lng[target],
        ) / MAX_SPEED_MPS

    def shortest_path(self, source, target):
        """A* search; returns [(edge_index, reversed), ...] or None."""

        if source == target:
            return []

        best = {source: 0.0}
        previous = {}
        queue = [(self._heuristic(source, target), 0.0, source)]

        while queue:
            _, cost, node = heapq.heappop(queue)

            if node == target:
                break

            if cost > best.get(node, math.inf):
                continue

            for neighbour, seconds, _, edge, backwards in self.adjacency[node]:
                new_cost = cost + seconds

                if new_cost < best.get(neighbour, math.inf):
                    best[neighbour] = new_cost
                    previous[neighbour] = (node, edge, backwards)
                    heapq.heappush(
                        queue,
                        (
                            new_cost + self._heuristic(neighbour, target),
                            new_cost,
                            neighbour,
                        ),
                    )
        else:
            return None

        steps = []
        node = target

        while node != source:
            node, edge, backwards = previous[node]
            steps.append((node, edge, backwards))

        steps.reverse()
        return steps

    def leg(self, start, end):
        """Route between two (lat, lng) points."""

        source = self.nearest_node(*start)
        target = self.nearest_node(*end)

        if source is None or target is None:
            return None

        steps = self.shortest_path(source, target)

        if steps is None:
            return None

        coordinates = [list(start), [self.lat[source], self.lng[source]]]
        distance = distance_m(*start, self.lat[source], self.lng[source])
        duration = 0.0

        for from_node, edge, backwards in steps:
            to_node, seconds, length = None, 0.0, 0

            for neighbour, edge_seconds, edge_length, index, back in (
                self.adjacency[from_node]
            ):
                if index == edge and back == backwards:
                    to_node = neighbour
                    seconds, length = edge_seconds, edge_length
                    break

            flat = self.shapes[edge]
            shape = [
                [flat[i] / self.scale, flat[i + 1] / self.scale]
                for i in range(0, len(flat), 2)
            ]
            coordinates.extend(reversed(shape) if backwards else shape)
            coordinates.append([self.lat[to_node], self.lng[to_node]])
            distance += length
            duration += seconds

        coordinates.append(list(end))
        distance += distance_m(*end, self.lat[target], self.lng[target])

        return {
            "coordinates": coordinates,
            "distance_m": distance,
            "duration_s": duration,
        }


def distance_m(lat_a, lng_a, lat_b, lng_b):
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


def get_graph():
    """The road graph, or None when no graph file is installed."""

    global _graph

    if _graph is None:
        with _lock:
            if _graph is None:
                try:
                    with gzip.open(
                        settings.RIDE_ROAD_GRAPH_FILE,
                        "rt",
                        encoding="utf-8",
                    ) as handle:
                        _graph = RoadGraph(json.load(handle))
                except OSError:
                    return None

    return _graph


@lru_cache(maxsize=512)
def _cached_route(points):
    graph = get_graph()

    if graph is None:
        return None

    coordinates = []
    distance = 0.0
    duration = 0.0

    for start, end in zip(points, points[1:]):
        leg = graph.leg(start, end)

        if leg is None:
            # Unreachable by road: draw that part straight.
            leg = {
                "coordinates": [list(start), list(end)],
                "distance_m": distance_m(*start, *end),
                "duration_s": distance_m(*start, *end) / (25 / 3.6),
            }

        coordinates.extend(leg["coordinates"][1 if coordinates else 0:])
        distance += leg["distance_m"]
        duration += leg["duration_s"]

    return {
        "coordinates": [
            [round(lat, 6), round(lng, 6)] for lat, lng in coordinates
        ],
        "distance_m": round(distance),
        "duration_s": round(duration),
    }


def route(points):
    """
    Driving route through a list of (lat, lng) points, or None when
    no road graph is available.
    """

    key = tuple((round(lat, 5), round(lng, 5)) for lat, lng in points)
    return _cached_route(key)
