import pytest

from risk.sampling import haversine_m
from routing.geometry import densify, offset_midpoint, overlap_fraction, simplify


def test_simplify_drops_collinear_points_and_keeps_ends():
    line = [(30.0 + i * 0.001, -97.0) for i in range(500)]
    out = simplify(line, tolerance_m=10)
    assert out == [line[0], line[-1]]


def test_simplify_keeps_corners():
    pts = [(30.0, -97.0), (30.05, -97.0), (30.1, -97.0), (30.1, -96.95), (30.1, -96.9)]
    out = simplify(pts, tolerance_m=10)
    assert (30.1, -97.0) in out
    assert out[0] == pts[0] and out[-1] == pts[-1]


def test_simplify_short_inputs():
    assert simplify([]) == []
    assert simplify([(1.0, 2.0)]) == [(1.0, 2.0)]


def test_densify_spacing():
    pts = densify([(30.0, -97.0), (30.1, -97.0)], spacing_m=500)
    gaps = [haversine_m(a, b) for a, b in zip(pts, pts[1:], strict=False)]
    assert max(gaps) <= 500 + 1e-6
    assert pts[0] == (30.0, -97.0) and pts[-1] == pytest.approx((30.1, -97.0))


def test_overlap_identical_and_disjoint():
    a = [(30.0, -97.0), (30.5, -97.0)]
    b = [(30.0, -96.0), (30.5, -96.0)]  # ~60 mi east
    assert overlap_fraction(a, a) == pytest.approx(1.0)
    assert overlap_fraction(a, b) == pytest.approx(0.0)


def test_overlap_partial():
    shared = [(30.0, -97.0), (30.5, -97.0)]
    a = shared + [(30.5, -96.5)]  # then heads east
    frac = overlap_fraction(a, shared)
    assert 0.4 < frac < 0.7


def test_offset_midpoint_is_perpendicular_and_scaled():
    o, d = (30.0, -97.0), (31.0, -97.0)  # due north
    left = offset_midpoint(o, d, 0.2)
    right = offset_midpoint(o, d, -0.2)
    assert left[0] == pytest.approx(30.5, abs=1e-6) and left[1] < -97.0  # left of northbound is west
    assert right[1] > -97.0
    assert haversine_m((30.5, -97.0), left) == pytest.approx(0.2 * haversine_m(o, d), rel=0.01)
