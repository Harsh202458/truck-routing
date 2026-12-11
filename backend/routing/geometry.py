"""Polyline utilities: simplification, route overlap and detour via-points.

Distances use a local equirectangular projection, which is accurate to well under 1%
over the few-hundred-metre scales these helpers work at.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence

from risk.sampling import EARTH_RADIUS_M, LatLon, haversine_m

_DEG = math.pi / 180


def _project(p: LatLon, lat0: float) -> tuple[float, float]:
    """Project to metres on a plane tangent at latitude ``lat0``."""
    return (p[1] * _DEG * EARTH_RADIUS_M * math.cos(lat0 * _DEG), p[0] * _DEG * EARTH_RADIUS_M)


def simplify(points: Sequence[LatLon], tolerance_m: float = 40.0) -> list[LatLon]:
    """Douglas–Peucker simplification (iterative, so long routes cannot hit the recursion limit).

    TomTom polylines have a point every few metres, so a linear radial pass first drops points
    closer than half the tolerance to the last kept one; Douglas–Peucker then runs on far fewer
    points. Every dropped point stays within ``tolerance_m`` of the result.
    """
    if len(points) <= 2:
        return list(points)
    lat0 = sum(p[0] for p in points) / len(points)
    radial = tolerance_m / 2
    radial_sq = radial * radial
    kept_pts = [points[0]]
    xy = [_project(points[0], lat0)]
    for p in points[1:-1]:
        x, y = _project(p, lat0)
        lx, ly = xy[-1]
        if (x - lx) ** 2 + (y - ly) ** 2 >= radial_sq:
            kept_pts.append(p)
            xy.append((x, y))
    kept_pts.append(points[-1])
    xy.append(_project(points[-1], lat0))
    points = kept_pts
    n = len(points)
    if n <= 2:
        return list(points)
    tolerance_m -= radial  # the radial pass may already have moved the line by up to ``radial``
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        (x1, y1), (x2, y2) = xy[start], xy[end]
        dx, dy = x2 - x1, y2 - y1
        seg_len_sq = dx * dx + dy * dy
        max_dist, index = -1.0, -1
        # Squared distances: same ordering, no square root in the hot loop.
        for i in range(start + 1, end):
            px, py = xy[i]
            if seg_len_sq == 0:
                ex, ey = px - x1, py - y1
            else:
                t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
                t = 0.0 if t < 0.0 else 1.0 if t > 1.0 else t
                ex, ey = px - (x1 + t * dx), py - (y1 + t * dy)
            dist = ex * ex + ey * ey
            if dist > max_dist:
                max_dist, index = dist, i
        if max_dist > tolerance_m * tolerance_m:
            keep[index] = True
            stack.append((start, index))
            stack.append((index, end))
    return [p for p, k in zip(points, keep, strict=True) if k]


def densify(points: Sequence[LatLon], spacing_m: float) -> list[LatLon]:
    """Insert points so no two consecutive points are more than ``spacing_m`` apart."""
    if not points:
        return []
    out = [points[0]]
    for a, b in zip(points, points[1:], strict=False):
        d = haversine_m(a, b)
        steps = max(1, math.ceil(d / spacing_m))
        for k in range(1, steps + 1):
            t = k / steps
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return out


def overlap_fraction(
    candidate: Sequence[LatLon], other: Sequence[LatLon], threshold_m: float = 300.0
) -> float:
    """Share of ``candidate``'s length that runs within ``threshold_m`` of ``other``."""
    if len(candidate) < 2 or len(other) < 2:
        return 0.0
    cell = 0.01  # ~1.1 km; threshold is well inside one neighbouring cell
    grid: dict[tuple[int, int], list[LatLon]] = defaultdict(list)
    for p in densify(other, threshold_m / 2):
        grid[(math.floor(p[0] / cell), math.floor(p[1] / cell))].append(p)

    def near(p: LatLon) -> bool:
        ci, cj = math.floor(p[0] / cell), math.floor(p[1] / cell)
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for q in grid.get((ci + di, cj + dj), ()):
                    if haversine_m(p, q) <= threshold_m:
                        return True
        return False

    pts = densify(candidate, 250.0)
    shared = total = 0.0
    for a, b in zip(pts, pts[1:], strict=False):
        d = haversine_m(a, b)
        total += d
        if near(a) and near(b):
            shared += d
    return shared / total if total else 0.0


def offset_midpoint(origin: LatLon, destination: LatLon, fraction: float) -> LatLon:
    """A point beside the midpoint of origin→destination, offset perpendicular to the trip.

    ``fraction`` is the offset as a share of the straight-line distance; its sign picks the side.
    """
    lat0 = (origin[0] + destination[0]) / 2
    (x1, y1), (x2, y2) = _project(origin, lat0), _project(destination, lat0)
    mx, my = (x1 + x2) / 2, (y1 + y2) / 2
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length == 0:
        return origin
    nx, ny = -dy / length, dx / length  # unit normal (left of travel direction)
    ox, oy = mx + nx * length * fraction, my + ny * length * fraction
    lat = oy / (EARTH_RADIUS_M * _DEG)
    lon = ox / (EARTH_RADIUS_M * _DEG * math.cos(lat0 * _DEG))
    return (lat, lon)
