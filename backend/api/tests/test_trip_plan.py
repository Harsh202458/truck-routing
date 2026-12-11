"""End-to-end API tests with TomTom and Open-Meteo replaced by deterministic fakes."""

from datetime import UTC, datetime, timedelta

import pytest
from rest_framework.test import APIClient

from api import services
from common.errors import UpstreamError
from routing.tomtom import Place, RouteOption
from weather.open_meteo import WeatherSample

DEP = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=2)


def route(lon, hours, source="tomtom"):
    pts = [(30.0 + i * 0.02, lon) for i in range(51)]  # ~69 mi due north
    dist = 111_000.0
    return RouteOption(
        points=pts,
        distance_m=dist,
        duration_s=hours * 3600,
        traffic_delay_s=0,
        time_profile=[(0.0, 0.0), (dist, hours * 3600)],
        source=source,
    )


class FakeForecast:
    """Strong wind (40 mph) on the western route only; calm elsewhere."""

    grid_deg = 0.1

    def at(self, point, when):
        wind = 40.0 if point[1] < -97.05 else 5.0
        return WeatherSample(wind_mph=wind, gust_mph=wind + 10, rain_in_hr=0.0, snow_in_hr=0.0)


@pytest.fixture
def fakes(monkeypatch):
    routes = [route(-97.1, 1.0), route(-97.0, 1.3), route(-96.9, 1.5, source="detour")]
    monkeypatch.setattr(services, "route_options", lambda *a, **k: routes)
    monkeypatch.setattr(services, "fetch_forecast", lambda *a, **k: FakeForecast())
    monkeypatch.setattr(
        services,
        "geocode",
        lambda q, limit=1: [Place(q.title(), 30.0, -97.0)] if q != "nowhere" else [],
    )


def body(**over):
    b = {
        "origin": {"label": "Austin", "lat": 30.0, "lon": -97.0},
        "destination": {"label": "Waco", "lat": 31.0, "lon": -97.0},
        "departure": DEP.isoformat(),
        "load_lbs": 42_000,
    }
    b.update(over)
    return b


@pytest.fixture
def client():
    return APIClient()


def test_plan_happy_path(client, fakes):
    r = client.post("/api/trip-plan", body(), format="json")
    assert r.status_code == 200, r.json()
    j = r.json()
    assert [rt["id"] for rt in j["routes"]] == ["A", "B", "C"]
    assert j["intervals"] == [10, 25, 50]

    a = j["routes"][0]
    for interval in ("10", "25", "50"):
        cps = a["intervals"][interval]["checkpoints"]
        assert cps[0]["mile"] == 0
        assert cps[-1]["mile"] == pytest.approx(69.0, abs=0.1)
        etas = [datetime.fromisoformat(c["eta"]) for c in cps]
        assert etas == sorted(etas)
        assert etas[0] == DEP and etas[-1] == DEP + timedelta(hours=1)

    # 40 mph with a 42,000 lb load is Severe (load rule), so the fastest route A loses.
    cp = a["intervals"]["10"]["checkpoints"][1]
    assert cp["level_label"] == "Severe" and cp["load_adjusted"]
    assert a["intervals"]["10"]["summary"]["severe_miles"] == pytest.approx(69.0, abs=0.1)
    rec = j["recommendation"]["10"]
    assert rec["route_id"] == "B"
    assert rec["ranking"] == ["B", "C", "A"]
    assert "Severe miles" in rec["reason"]
    assert any("via-point" in n for n in j["notes"])
    assert a["geometry"][0] == [-97.1, 30.0]  # GeoJSON order: [lon, lat]


def test_lighter_load_changes_outcome(client, fakes):
    j = client.post("/api/trip-plan", body(load_lbs=30_000), format="json").json()
    cp = j["routes"][0]["intervals"]["10"]["checkpoints"][1]
    assert cp["level_label"] == "High" and not cp["load_adjusted"]
    assert j["recommendation"]["10"]["route_id"] == "B"  # fewer High miles still wins


def test_geocodes_labels_without_coordinates(client, fakes):
    r = client.post(
        "/api/trip-plan",
        body(origin={"label": "austin"}, destination={"label": "waco", "lat": 31, "lon": -97}),
        format="json",
    )
    assert r.status_code == 200
    assert r.json()["origin"]["label"] == "Austin"


@pytest.mark.parametrize(
    "override,status,fragment",
    [
        ({"load_lbs": 90_000}, 400, "Load lbs"),
        ({"load_lbs": -1}, 400, "Load lbs"),
        ({"departure": "2020-01-01T00:00:00Z"}, 400, "past"),
        ({"departure": (datetime.now(UTC) + timedelta(days=30)).isoformat()}, 400, "within the next"),
        ({"origin": {"label": "x", "lat": 30.0}}, 400, "both lat and lon"),
        ({"origin": {"label": "nowhere"}}, 422, "Could not find"),
        ({"destination": {"label": "Austin", "lat": 30.0, "lon": -97.0}}, 422, "same place"),
        ({"destination": {"label": "Far", "lat": 64.0, "lon": -150.0}}, 422, "limited to"),
    ],
)
def test_validation(client, fakes, override, status, fragment):
    r = client.post("/api/trip-plan", body(**override), format="json")
    assert r.status_code == status
    assert fragment in r.json()["error"]


def test_missing_body_fields(client, fakes):
    r = client.post("/api/trip-plan", {}, format="json")
    assert r.status_code == 400
    assert "fields" in r.json()


def test_upstream_failure_is_clean_json(client, monkeypatch, fakes):
    def boom(*a, **k):
        raise UpstreamError("Open-Meteo returned HTTP 503", service="Open-Meteo")

    monkeypatch.setattr(services, "fetch_forecast", boom)
    r = client.post("/api/trip-plan", body(), format="json")
    assert r.status_code == 502
    assert r.json() == {"error": "Open-Meteo returned HTTP 503", "service": "Open-Meteo"}


def test_unexpected_error_hides_details(client, monkeypatch, fakes):
    def boom(*a, **k):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(services, "fetch_forecast", boom)
    r = client.post("/api/trip-plan", body(), format="json")
    assert r.status_code == 500
    assert "secret" not in r.json()["error"]


def test_geocode_endpoint(client, monkeypatch):
    from api import views

    monkeypatch.setattr(views, "tomtom_geocode", lambda q: [Place("Denver, CO", 39.7, -105.0)])
    r = client.get("/api/geocode", {"q": "den"})
    assert r.status_code == 200
    assert r.json() == {"results": [{"label": "Denver, CO", "lat": 39.7, "lon": -105.0}]}
    assert client.get("/api/geocode").status_code == 400


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_heatmap_endpoint(client, monkeypatch):
    monkeypatch.setattr(services, "fetch_forecast", lambda *a, **k: FakeForecast())
    geometry = [[-97.1, 30.0 + i * 0.1] for i in range(11)]
    r = client.post(
        "/api/heatmap",
        {"routes": [geometry], "departure": (DEP + timedelta(minutes=17)).isoformat(), "load_lbs": 42_000},
        format="json",
    )
    assert r.status_code == 200, r.json()
    j = r.json()
    assert len(j["hours"]) == 49
    expected_start = (DEP + timedelta(minutes=17)).replace(second=0)  # departure minute, not the floored hour
    assert datetime.fromisoformat(j["start"]) == expected_start
    n = len(j["cells"])
    assert n > 0
    for key in ("risk", "wind_mph", "rain_in_hr", "snow_in_hr"):
        assert len(j[key]) == 49 and all(len(row) == n for row in j[key])
    # cells west of -97.05 get 40 mph wind -> Severe with a 42,000 lb load
    west = [i for i, (lon, _lat) in enumerate(j["cells"]) if lon < -97.05]
    assert west and all(j["risk"][0][i] == 3 for i in west)


@pytest.mark.parametrize(
    "payload,fragment",
    [
        ({"routes": []}, "Routes"),
        ({"routes": [[[-97, 30]]]}, "Routes"),
        ({"routes": [[[-200, 30], [-97, 31]]]}, "lon, lat"),
    ],
)
def test_heatmap_validation(client, payload, fragment):
    base = {"departure": DEP.isoformat(), "load_lbs": 1000}
    r = client.post("/api/heatmap", {**base, **payload}, format="json")
    assert r.status_code == 400
    assert fragment in r.json()["error"]


def test_spa_fallback_serves_index(client, settings, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>")
    settings.FRONTEND_DIST = tmp_path
    r = client.get("/some/client/route")
    assert r.status_code == 200 and b"<title>app</title>" in r.content
    assert "no-cache" in r["Cache-Control"]


def test_spa_missing_build(client, settings, tmp_path):
    settings.FRONTEND_DIST = tmp_path
    assert client.get("/").status_code == 503


def test_unknown_api_path_is_404(client):
    assert client.get("/api/nope").status_code == 404


def test_weather_needed_round_trip(client, monkeypatch, fakes):
    """Server refused by Open-Meteo -> 202 with the requests to make -> retry with data -> plan."""
    from weather import open_meteo as om

    seen = []

    def fake_fetch(points, start, end, budget=om.CELL_BUDGET, *, supplied=None, browser_can_fetch=False):
        seen.append((supplied, browser_can_fetch))
        if not supplied:
            raise om.WeatherNeeded([([(30.0, -97.0)], (DEP.date(),))])
        return FakeForecast()

    monkeypatch.setattr(services, "fetch_forecast", fake_fetch)
    r = client.post("/api/trip-plan", body(), format="json", HTTP_X_CLIENT_WEATHER="1")
    assert r.status_code == 202
    j = r.json()
    assert j["code"] == "weather_needed"
    assert j["weather_request"]["chunks"][0]["latitude"] == "30.0000"

    loc = {
        "units": {"wind_speed_10m": "mp/h", "wind_gusts_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
        "start": "2030-01-01T00:00",
        "values": {"wind_speed_10m": [5], "wind_gusts_10m": [9], "rain": [0], "snowfall": [0]},
    }
    weather = [{"latitude": "30.0000", "longitude": "-97.0000", "locations": [loc]}]
    r = client.post("/api/trip-plan", body(weather=weather), format="json", HTTP_X_CLIENT_WEATHER="1")
    assert r.status_code == 200, r.json()
    assert seen[0] == (None, True)
    assert seen[1][1] is True and (30.0, -97.0) in seen[1][0]


def test_malformed_weather_is_a_400(client, fakes):
    r = client.post("/api/trip-plan", body(weather=[{"latitude": "1"}]), format="json")
    assert r.status_code == 400
    assert r.json()["error"].startswith("Weather:")


def test_realistic_amount_of_supplied_weather_is_accepted(client, monkeypatch, fakes):
    """A long trip sends ~250 cells in 3 chunks: limits must count chunks, not parsed cells."""
    seen = {}

    def fake_fetch(*a, supplied=None, **k):
        seen["cells"] = len(supplied or {})
        return FakeForecast()

    monkeypatch.setattr(services, "fetch_forecast", fake_fetch)
    loc = {
        "units": {"wind_speed_10m": "mp/h", "wind_gusts_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
        "start": "2030-01-01T00:00",
        "values": {v: [1.0] * 48 for v in ("wind_speed_10m", "wind_gusts_10m", "rain", "snowfall")},
    }
    chunks = []
    for c in range(3):
        lats = [f"{30 + (c * 100 + i) * 0.1:.4f}" for i in range(84)]
        chunks.append(
            {"latitude": ",".join(lats), "longitude": ",".join(["-97.0000"] * 84), "locations": [loc] * 84}
        )
    r = client.post("/api/trip-plan", body(weather=chunks), format="json", HTTP_X_CLIENT_WEATHER="1")
    assert r.status_code == 200, r.json()
    assert seen["cells"] == 252
