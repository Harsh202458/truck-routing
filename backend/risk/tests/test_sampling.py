import itertools
import math

import pytest

from risk.sampling import METERS_PER_MILE, cumulative_distances_m, haversine_m, sample_checkpoints

# Roughly a straight line north along a meridian: 1 degree latitude ~= 69.09 mi.
LINE = [(30.0, -97.0), (31.0, -97.0), (32.0, -97.0)]


def total_miles(points):
    return cumulative_distances_m(points)[-1] / METERS_PER_MILE


def test_haversine_known_distance():
    # One degree of latitude is ~111.2 km.
    assert haversine_m((0, 0), (1, 0)) == pytest.approx(111_195, rel=1e-3)


@pytest.mark.parametrize("interval", [10, 25, 50])
def test_checkpoints_cover_route(interval):
    cps = sample_checkpoints(LINE, interval, total_duration_s=3600 * 2)
    total = total_miles(LINE)
    assert cps[0].mile == 0
    assert cps[-1].mile == pytest.approx(total)
    assert (cps[-1].lat, cps[-1].lon) == pytest.approx(LINE[-1])
    # Interior spacing equals the interval; the last gap may be shorter.
    gaps = [b.mile - a.mile for a, b in itertools.pairwise(cps)]
    assert all(g == pytest.approx(interval) for g in gaps[:-1])
    assert 0 < gaps[-1] <= interval + 1e-9
    assert len(cps) == math.ceil(total / interval) + 1
    # Segment miles add up exactly to the route length.
    assert sum(c.segment_miles for c in cps) == pytest.approx(total)


def test_eta_constant_speed_and_monotone():
    cps = sample_checkpoints(LINE, 10, total_duration_s=7200)
    total = total_miles(LINE)
    for c in cps:
        assert c.eta_offset_s == pytest.approx(7200 * c.mile / total)
    etas = [c.eta_offset_s for c in cps]
    assert etas == sorted(etas)
    assert etas[-1] == pytest.approx(7200)


def test_eta_follows_time_profile():
    total_m = cumulative_distances_m(LINE)[-1]
    # First half slow (1.5 h), second half fast (0.5 h).
    profile = [(0, 0), (total_m / 2, 5400), (total_m, 7200)]
    cps = sample_checkpoints(LINE, 25, total_duration_s=7200, time_profile=profile)
    mid = min(cps, key=lambda c: abs(c.mile - total_miles(LINE) / 2))
    assert cps[-1].eta_offset_s == pytest.approx(7200)
    assert mid.eta_offset_s > 3600  # slower first half pushes the midpoint ETA later


def test_short_route_has_origin_and_destination():
    pts = [(30.0, -97.0), (30.01, -97.0)]  # ~0.7 mi
    cps = sample_checkpoints(pts, 50, total_duration_s=120)
    assert len(cps) == 2
    assert sum(c.segment_miles for c in cps) == pytest.approx(total_miles(pts))


@pytest.mark.parametrize("bad", [0, -5])
def test_invalid_interval(bad):
    with pytest.raises(ValueError):
        sample_checkpoints(LINE, bad, 100)


def test_degenerate_route():
    with pytest.raises(ValueError):
        sample_checkpoints([(30, -97)], 10, 100)
    with pytest.raises(ValueError):
        sample_checkpoints([(30, -97), (30, -97)], 10, 100)


def test_official_length_scaling():
    official_m = cumulative_distances_m(LINE)[-1] * 1.01  # provider says the road is 1% longer
    cps = sample_checkpoints(LINE, 10, total_duration_s=7200, total_length_m=official_m)
    assert cps[-1].mile == pytest.approx(official_m / METERS_PER_MILE)
    assert sum(c.segment_miles for c in cps) == pytest.approx(official_m / METERS_PER_MILE)
    assert (cps[-1].lat, cps[-1].lon) == pytest.approx(LINE[-1])
