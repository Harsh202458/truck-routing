"""Grid cells covering the trip corridor (a band around every route) for the weather heatmap."""

from __future__ import annotations

import math
from collections.abc import Sequence

from risk.sampling import METERS_PER_MILE, LatLon, haversine_m
from routing.geometry import densify, simplify

from .open_meteo import Cell, cell_of

CORRIDOR_GRID_STEPS_DEG = (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.75, 1.0)
CORRIDOR_BUFFER_MILES = 25.0
# A long plan (<=250 cells) plus its heatmap (<=240) stays under Open-Meteo's 600 locations/min.
CORRIDOR_CELL_BUDGET = 240
_M_PER_DEG_LAT = 111_195.0


def _cells_near(point: LatLon, grid: float, buffer_m: float) -> set[Cell]:
    lat, lon = point
    k_lat = math.ceil(buffer_m / _M_PER_DEG_LAT / grid)
    cos_lat = max(0.2, math.cos(math.radians(lat)))
    k_lon = math.ceil(buffer_m / (_M_PER_DEG_LAT * cos_lat) / grid)
    centre = cell_of(point, grid)
    out: set[Cell] = set()
    for i in range(-k_lat, k_lat + 1):
        for j in range(-k_lon, k_lon + 1):
            cell = (round(centre[0] + i * grid, 4), round(centre[1] + j * grid, 4))
            if haversine_m(point, cell) <= buffer_m:
                out.add(cell)
    return out


def corridor_cells(
    routes: Sequence[Sequence[LatLon]],
    buffer_miles: float = CORRIDOR_BUFFER_MILES,
    budget: int = CORRIDOR_CELL_BUDGET,
) -> tuple[float, list[Cell]]:
    """The finest grid whose corridor fits ``budget`` cells, and those cells (sorted)."""
    buffer_m = buffer_miles * METERS_PER_MILE
    simplified = [simplify(r, tolerance_m=500) for r in routes if len(r) >= 2]
    if not simplified:
        raise ValueError("at least one route with two or more points is required")
    cells: set[Cell] = set()
    for grid in CORRIDOR_GRID_STEPS_DEG:
        spacing_m = grid * _M_PER_DEG_LAT / 2
        anchors = {cell_of(p, grid / 2) for r in simplified for p in densify(r, spacing_m)}
        cells = set()
        for p in anchors:
            cells |= _cells_near(p, grid, buffer_m)
            if len(cells) > budget:
                break
        if len(cells) <= budget:
            return grid, sorted(cells)
    return CORRIDOR_GRID_STEPS_DEG[-1], sorted(cells)
