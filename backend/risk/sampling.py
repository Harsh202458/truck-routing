"""Place checkpoints along a route polyline and estimate the truck's arrival time at each.

* Checkpoints are placed every ``interval_miles`` along the driven path, plus the
  origin (mile 0) and the destination (the final mile marker).
* ETA comes from a piecewise-linear time profile: knots of (distance_m, time_s)
  along the route. With only the route's total distance and duration this is a
  constant average speed; with per-instruction offsets from the routing API it
  reflects slower and faster stretches.
* Each checkpoint "owns" half the distance to its neighbours (``segment_miles``),
  so the segments add up exactly to the route length. Risk miles are counted from
  these segments.
"""

from __future__ import annotations

import bisect
import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344

LatLon = tuple[float, float]


def haversine_m(a: LatLon, b: LatLon) -> float:
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def cumulative_distances_m(points: Sequence[LatLon]) -> list[float]:
    out = [0.0]
    for prev, cur in itertools.pairwise(points):
        out.append(out[-1] + haversine_m(prev, cur))
    return out


def _interpolate(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """Linear interpolation on monotone non-decreasing ``xs``; clamps outside the range."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect.bisect_right(xs, x)
    x0, x1 = xs[i - 1], xs[i]
    if x1 == x0:
        return ys[i]
    t = (x - x0) / (x1 - x0)
    return ys[i - 1] + t * (ys[i] - ys[i - 1])


@dataclass(frozen=True)
class Checkpoint:
    index: int
    lat: float
    lon: float
    mile: float
    eta_offset_s: float
    segment_miles: float


def sample_checkpoints(
    points: Sequence[LatLon],
    interval_miles: float,
    total_duration_s: float,
    time_profile: Sequence[tuple[float, float]] | None = None,
    total_length_m: float | None = None,
    cumulative_m: Sequence[float] | None = None,
) -> list[Checkpoint]:
    """Return checkpoints every ``interval_miles`` along ``points`` (origin and destination included).

    ``time_profile`` is an optional list of (distance_m, elapsed_s) knots. Distances in the
    profile are rescaled onto the polyline's own measured length so the two always agree.

    ``total_length_m`` is the routing provider's official route length. When given, distances
    measured along the polyline are scaled to it so mile markers, segment miles and the route's
    reported distance agree exactly (the raw polyline length differs by a fraction of a percent).

    ``cumulative_m`` may pass ``cumulative_distances_m(points)`` when sampling one route at several
    intervals, so the distances along a long polyline are measured once.
    """
    if interval_miles <= 0:
        raise ValueError("interval_miles must be positive")
    if len(points) < 2:
        raise ValueError("a route needs at least two points")

    cum = list(cumulative_m) if cumulative_m is not None else cumulative_distances_m(points)
    if cum[-1] <= 0:
        raise ValueError("route has zero length")
    if total_length_m is not None and total_length_m > 0:
        factor = total_length_m / cum[-1]
        cum = [d * factor for d in cum]
    total_m = cum[-1]

    if time_profile and len(time_profile) >= 2:
        prof_d = [d for d, _ in time_profile]
        prof_t = [t for _, t in time_profile]
        scale = total_m / prof_d[-1] if prof_d[-1] > 0 else 1.0
        prof_d = [d * scale for d in prof_d]
        # Guard against non-monotone data from upstream.
        for i in range(1, len(prof_d)):
            prof_d[i] = max(prof_d[i], prof_d[i - 1])
            prof_t[i] = max(prof_t[i], prof_t[i - 1])
    else:
        prof_d = [0.0, total_m]
        prof_t = [0.0, float(total_duration_s)]

    step_m = interval_miles * METERS_PER_MILE
    targets: list[float] = []
    d = 0.0
    while d < total_m - 1e-6:
        targets.append(d)
        d += step_m
    targets.append(total_m)

    lats = [p[0] for p in points]
    lons = [p[1] for p in points]
    positions = [(_interpolate(cum, lats, t), _interpolate(cum, lons, t)) for t in targets]

    checkpoints: list[Checkpoint] = []
    n = len(targets)
    for i, t in enumerate(targets):
        left = (t - targets[i - 1]) / 2 if i > 0 else 0.0
        right = (targets[i + 1] - t) / 2 if i < n - 1 else 0.0
        lat, lon = positions[i]
        checkpoints.append(
            Checkpoint(
                index=i,
                lat=lat,
                lon=lon,
                mile=t / METERS_PER_MILE,
                eta_offset_s=_interpolate(prof_d, prof_t, t),
                segment_miles=(left + right) / METERS_PER_MILE,
            )
        )
    return checkpoints
