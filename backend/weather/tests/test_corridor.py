import pytest

from risk.sampling import METERS_PER_MILE, haversine_m
from weather.corridor import corridor_cells


def line(lat0, lat1, lon, n=100):
    return [(lat0 + (lat1 - lat0) * i / (n - 1), lon) for i in range(n)]


def test_cells_lie_within_buffer_and_cover_route():
    route = line(30.0, 31.0, -97.0)
    grid, cells = corridor_cells([route], buffer_miles=20, budget=500)
    assert grid == 0.1
    buffer_m = 20 * METERS_PER_MILE
    # every cell is near the route (allow half a cell for the anchor snapping)
    slack = grid * 111_195
    assert all(min(haversine_m(c, p) for p in route) <= buffer_m + slack for c in cells)
    # every route point has a cell within one grid step
    assert all(min(haversine_m(c, p) for c in cells) <= slack for p in route)


def test_budget_coarsens_grid():
    route = line(30.0, 40.0, -97.0, n=400)
    grid, cells = corridor_cells([route], budget=240)
    assert len(cells) <= 240
    assert grid > 0.1


def test_multiple_routes_union():
    a = line(30.0, 30.5, -97.0)
    b = line(30.0, 30.5, -95.0)  # ~120 mi east: corridors don't touch
    _, ca = corridor_cells([a], budget=1000)
    _, cab = corridor_cells([a, b], budget=1000)
    assert len(cab) == pytest.approx(2 * len(ca), rel=0.15)


def test_requires_a_route():
    with pytest.raises(ValueError):
        corridor_cells([[(30.0, -97.0)]])
