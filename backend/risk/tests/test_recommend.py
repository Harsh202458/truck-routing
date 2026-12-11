import pytest

from risk.levels import RiskLevel as L
from risk.recommend import ScoredSegment as S
from risk.recommend import recommend, summarize


def route(rid, duration_h, **miles):
    segs = [S(L[name.upper()], m) for name, m in miles.items()]
    return summarize(rid, duration_h * 3600, segs)


def test_summary_mile_weighted_average():
    s = route("A", 1, low=50, high=50)
    assert s.distance_miles == 100
    assert s.avg_risk == pytest.approx(1.0)
    assert s.max_level == L.HIGH


def test_no_travel_beats_everything():
    a = route("A", 1, no_travel=1, low=99)
    b = route("B", 9, severe=100)
    assert recommend([a, b]).route_id == "B"


def test_fewest_severe_miles_first():
    a = route("A", 1, severe=10, low=90)
    b = route("B", 5, severe=5, high=95)
    rec = recommend([a, b])
    assert rec.route_id == "B"
    assert rec.reason == (
        "Route B has fewer Severe miles (5.0 mi vs 10.0 mi) than the fastest route, Route A. "
        "It takes 4 h 0 min longer, but weather risk comes first."
    )


def test_then_fewest_high_miles():
    a = route("A", 1, high=20, low=80)
    b = route("B", 2, high=10, moderate=90)
    assert recommend([a, b]).route_id == "B"


def test_then_lowest_average_risk():
    a = route("A", 1, moderate=60, low=40)
    b = route("B", 2, moderate=30, low=70)
    rec = recommend([a, b])
    assert rec.route_id == "B"
    assert "lower average risk (0.30 vs 0.60)" in rec.reason


def test_then_shortest_time():
    a = route("A", 3, low=100)
    b = route("B", 2, low=100)
    rec = recommend([a, b])
    assert rec.route_id == "B"
    assert rec.reason == (
        "All routes carry the same weather risk, so the fastest wins: "
        "Route B is 1 h 0 min faster than Route A."
    )


def test_float_noise_does_not_decide():
    a = route("A", 1, severe=5.0000001, low=95)
    b = route("B", 2, severe=5.0, low=95)
    assert recommend([a, b]).route_id == "A"  # tie on severe -> shorter time wins


def test_ranking_order_and_blocked_warning():
    a = route("A", 1, no_travel=5, low=95)
    b = route("B", 1, no_travel=2, low=98)
    c = route("C", 1, no_travel=9, low=91)
    rec = recommend([a, b, c])
    assert rec.ranking == ["B", "A", "C"]
    assert rec.all_routes_blocked
    assert rec.warnings


def test_single_route():
    rec = recommend([route("A", 1, low=10)])
    assert rec.route_id == "A"
    assert "only" in rec.reason


def test_empty():
    with pytest.raises(ValueError):
        recommend([])


def test_reason_compares_with_fastest_not_runner_up():
    fast_but_severe = route("A", 1, severe=50, low=50)
    safe = route("B", 1.2, low=100)
    safe_slow = route("C", 1.5, low=100)
    rec = recommend([fast_but_severe, safe, safe_slow])
    assert rec.route_id == "B"
    assert "fewer Severe miles (0.0 mi vs 50.0 mi) than the fastest route, Route A" in rec.reason


def test_reason_when_fastest_is_also_safest():
    rec = recommend([route("A", 1, low=100), route("B", 2, high=10, low=90)])
    assert rec.reason == (
        "Route A is the fastest route and also has fewer High miles (0.0 mi vs 10.0 mi) than Route B."
    )


def test_reason_for_exact_tie():
    rec = recommend([route("A", 1, low=100), route("B", 1, low=100)])
    assert rec.route_id == "A"
    assert "equivalent" in rec.reason
