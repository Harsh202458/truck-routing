from datetime import UTC, datetime, timedelta

import pytest

from common.errors import TripError, UpstreamError
from routing import tomtom
from routing.geometry import offset_midpoint

ORIGIN, DEST = (30.0, -97.0), (31.0, -97.0)


def raw_route(points, length_m=120_000, time_s=4000, legs=1):
    """A TomTom-shaped route payload."""
    pts = [{"latitude": la, "longitude": lo} for la, lo in points]
    if legs == 2:
        mid = len(pts) // 2
        leg_list = [{"points": pts[: mid + 1]}, {"points": pts[mid:]}]
    else:
        leg_list = [{"points": pts}]
    return {
        "summary": {"lengthInMeters": length_m, "travelTimeInSeconds": time_s, "trafficDelayInSeconds": 30},
        "legs": leg_list,
        "guidance": {
            "instructions": [
                {"routeOffsetInMeters": 0, "travelTimeInSeconds": 0},
                {"routeOffsetInMeters": length_m // 2, "travelTimeInSeconds": time_s * 0.7},
                {"routeOffsetInMeters": length_m, "travelTimeInSeconds": time_s},
            ]
        },
    }


def straight(lon, n=50):
    return [(30.0 + i / (n - 1), lon) for i in range(n)]


def test_parse_route_concatenates_legs_and_builds_profile():
    pts = straight(-97.0)
    r = tomtom.parse_route(raw_route(pts, legs=2))
    assert r.points == pts  # shared leg boundary point is not duplicated
    assert r.distance_m == 120_000 and r.duration_s == 4000 and r.traffic_delay_s == 30
    assert r.time_profile == [(0.0, 0.0), (60_000.0, 2800.0), (120_000.0, 4000.0)]


def test_parse_route_without_geometry_is_an_upstream_error():
    with pytest.raises(UpstreamError):
        tomtom.parse_route({"summary": {"lengthInMeters": 0}, "legs": []})


def test_gross_weight_adds_tare():
    assert tomtom.gross_weight_kg(45_000) == round(80_000 / 2.20462)


def test_departure_in_past_is_sent_as_now():
    assert tomtom._depart_param(datetime.now(UTC) - timedelta(minutes=5)) == "now"
    future = datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert tomtom._depart_param(future) == "2030-01-02T03:04:05+00:00"


@pytest.mark.parametrize(
    "body,exc",
    [
        ({"__status__": 400, "detailedError": {"code": "MAP_MATCHING_FAILURE", "message": "x"}}, TripError),
        ({"__status__": 404}, TripError),
        ({"__status__": 400, "detailedError": {"code": "BAD_INPUT", "message": "bad"}}, UpstreamError),
        ({"routes": []}, TripError),
    ],
)
def test_calculate_error_mapping(monkeypatch, settings, body, exc):
    settings.TOMTOM_API_KEY = "k"
    monkeypatch.setattr(tomtom, "get_json", lambda *a, **k: body)
    with pytest.raises(exc):
        tomtom._calculate([ORIGIN, DEST], datetime.now(UTC), 20_000, 2)


@pytest.mark.parametrize("alternatives", [0, 2])
def test_alternative_params_only_sent_when_requested(monkeypatch, settings, alternatives):
    """TomTom answers 400 to alternativeType with maxAlternatives=0 (the detour requests)."""
    settings.TOMTOM_API_KEY = "k"
    seen = {}

    def fake(url, params, **kw):
        seen.update(params)
        return {"routes": [raw_route(straight(-100.0))]}

    monkeypatch.setattr(tomtom, "get_json", fake)
    tomtom._calculate([ORIGIN, DEST], datetime.now(UTC), 20_000, alternatives)
    if alternatives:
        assert seen["maxAlternatives"] == 2 and seen["alternativeType"] == "anyRoute"
    else:
        assert "maxAlternatives" not in seen and "alternativeType" not in seen


def test_missing_api_key(settings):
    settings.TOMTOM_API_KEY = ""
    with pytest.raises(UpstreamError, match="not configured"):
        tomtom._calculate([ORIGIN, DEST], datetime.now(UTC), 20_000, 2)


def test_three_tomtom_routes_used_as_is(monkeypatch):
    calls = []

    def fake(locations, departure, load, alternatives):
        calls.append(len(locations))
        return [
            raw_route(straight(-97.0), time_s=4000),
            raw_route(straight(-96.9), time_s=4300),
            raw_route(straight(-97.1), time_s=4100),
        ]

    monkeypatch.setattr(tomtom, "_calculate", fake)
    routes = tomtom.route_options(ORIGIN, DEST, datetime.now(UTC), 20_000)
    assert [r.duration_s for r in routes] == [4000, 4100, 4300]  # fastest first
    assert calls == [2]  # no detour requests needed


def test_detour_fallback_filters_duplicates_and_slow_routes(monkeypatch):
    vias = {tuple(round(c, 6) for c in offset_midpoint(ORIGIN, DEST, f)): f for f in tomtom.DETOUR_OFFSETS}

    def fake(locations, departure, load, alternatives):
        if len(locations) == 2:
            return [raw_route(straight(-97.0), time_s=4000)]
        frac = vias[tuple(round(c, 6) for c in locations[1])]
        if frac == 0.2:
            return [raw_route(straight(-97.0), time_s=4050)]  # same road as primary -> rejected
        if frac == -0.2:
            return [raw_route(straight(-96.7), time_s=4500)]  # distinct -> accepted
        if frac == 0.35:
            return [raw_route(straight(-97.4), time_s=9000)]  # > 1.6x fastest -> rejected
        raise TripError("via point in a lake")  # -0.35 -> skipped

    monkeypatch.setattr(tomtom, "_calculate", fake)
    routes = tomtom.route_options(ORIGIN, DEST, datetime.now(UTC), 20_000)
    assert [r.source for r in routes] == ["tomtom", "detour"]
    assert routes[1].duration_s == 4500


def test_route_options_are_cached(monkeypatch):
    calls = []

    def fake(*args, **kwargs):
        calls.append(1)
        return [raw_route(straight(-97.0)), raw_route(straight(-96.8)), raw_route(straight(-97.2))]

    monkeypatch.setattr(tomtom, "_calculate", fake)
    dep = datetime.now(UTC) + timedelta(hours=2)
    tomtom.route_options(ORIGIN, DEST, dep, 20_000)
    tomtom.route_options(ORIGIN, DEST, dep, 20_000)
    assert len(calls) == 1


def test_geocode_parses_dedupes_and_caches(monkeypatch, settings):
    settings.TOMTOM_API_KEY = "k"
    calls = []
    body = {
        "results": [
            {"address": {"freeformAddress": "Denver, CO"}, "position": {"lat": 39.74, "lon": -104.99}},
            {"address": {"freeformAddress": "Denver, CO"}, "position": {"lat": 39.7, "lon": -104.9}},
            {
                "poi": {"name": "Union Station"},
                "address": {"freeformAddress": "1701 Wynkoop St, Denver, CO"},
                "position": {"lat": 39.75, "lon": -105.0},
            },
            {"address": {}, "position": {"lat": 1, "lon": 2}},
        ]
    }

    def fake(url, params, **kw):
        calls.append(url)
        return body

    monkeypatch.setattr(tomtom, "get_json", fake)
    places = tomtom.geocode("  Denver  ")
    assert [p.label for p in places] == ["Denver, CO", "Union Station, 1701 Wynkoop St, Denver, CO"]
    tomtom.geocode("denver")
    assert len(calls) == 1
    assert tomtom.geocode("d") == []
