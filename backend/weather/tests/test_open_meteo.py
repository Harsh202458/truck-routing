from datetime import UTC, datetime, timedelta

import pytest

from common.errors import UpstreamError
from weather import open_meteo as om

T0 = datetime(2030, 1, 1, 0, tzinfo=UTC)


def location_payload(hours=48, wind=None, rain=None, snow=None, units=None, start=T0):
    times = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)]
    return {
        "hourly_units": units
        or {"wind_speed_10m": "mp/h", "wind_gusts_10m": "mp/h", "rain": "inch", "snowfall": "inch"},
        "hourly": {
            "time": times,
            "wind_speed_10m": wind or [10.0] * hours,
            "wind_gusts_10m": [20.0] * hours,
            "rain": rain or [0.0] * hours,
            "snowfall": snow or [0.0] * hours,
        },
    }


def test_parse_location_converts_metric_units_and_nulls():
    payload = location_payload(
        hours=2,
        wind=[16.09344, None],
        rain=[25.4, None],
        snow=[2.54, 5.08],
        units={"wind_speed_10m": "km/h", "wind_gusts_10m": "km/h", "rain": "mm", "snowfall": "cm"},
    )
    out = om.parse_location(payload)
    first, second = out[T0.date()][T0], out[T0.date()][T0 + timedelta(hours=1)]
    assert first[0] == pytest.approx(10.0, rel=1e-4)
    assert first[2] == pytest.approx(1.0)
    assert first[3] == pytest.approx(1.0)
    assert second[0] == 0.0 and second[2] == 0.0 and second[3] == pytest.approx(2.0)


def test_parse_location_missing_fields():
    with pytest.raises(UpstreamError):
        om.parse_location({"hourly": {}})


def forecast_with(wind, rain, snow=None):
    cell = om.cell_of((30.0, -97.0), 0.1)
    data = om.parse_location(location_payload(hours=len(wind), wind=wind, rain=rain, snow=snow))
    hourly = {}
    for by_hour in data.values():
        hourly.update(by_hour)
    return om.Forecast({cell: hourly}, 0.1)


def test_wind_interpolates_and_precip_uses_hour_ending_after_instant():
    f = forecast_with(wind=[10, 30, 50, 50], rain=[0.0, 0.2, 0.6, 0.0])
    s = f.at((30.01, -97.01), T0 + timedelta(minutes=30))
    assert s.wind_mph == pytest.approx(20.0)
    assert s.rain_in_hr == pytest.approx(0.2)  # rain stamped 01:00 fell during 00:00-01:00
    on_the_hour = f.at((30.0, -97.0), T0 + timedelta(hours=1))
    assert on_the_hour.wind_mph == pytest.approx(30.0)
    assert on_the_hour.rain_in_hr == pytest.approx(0.6)  # driving 01:00-02:00


def test_out_of_range_is_an_upstream_error():
    f = forecast_with(wind=[10, 10], rain=[0, 0])
    with pytest.raises(UpstreamError):
        f.at((30.0, -97.0), T0 + timedelta(hours=5))


def test_choose_grid_respects_budget():
    line = [(30.0 + i * 0.05, -97.0) for i in range(400)]  # ~20 degrees of latitude
    assert om.choose_grid(line[:20], budget=200) == 0.1
    grid = om.choose_grid(line, budget=60)
    assert len({om.cell_of(p, grid) for p in line}) <= 60
    assert grid > 0.1


def test_fetch_forecast_batches_and_caches(monkeypatch):
    calls = []

    def fake_get_json(url, params, **kw):
        lats = params["latitude"].split(",")
        calls.append(len(lats))
        start = datetime.fromisoformat(params["start_date"]).replace(tzinfo=UTC)
        days = (datetime.fromisoformat(params["end_date"]).replace(tzinfo=UTC) - start).days + 1
        items = [location_payload(hours=24 * days, start=start) for _ in lats]
        return items if len(items) > 1 else items[0]

    monkeypatch.setattr(om, "get_json", fake_get_json)
    monkeypatch.setattr(om, "CHUNK", 3)
    pts = [(30.0 + i * 0.1, -97.0) for i in range(7)]
    f = om.fetch_forecast(pts, T0 + timedelta(hours=2), T0 + timedelta(hours=20))
    assert sorted(calls) == [1, 3, 3]
    assert f.at(pts[3], T0 + timedelta(hours=5)).wind_mph == pytest.approx(10.0)
    om.fetch_forecast(pts, T0 + timedelta(hours=2), T0 + timedelta(hours=20))
    assert len(calls) == 3  # second call fully served from cache


def test_fetch_forecast_location_count_mismatch(monkeypatch):
    monkeypatch.setattr(om, "get_json", lambda *a, **k: [location_payload()])
    with pytest.raises(UpstreamError, match="number of locations"):
        om.fetch_forecast([(30.0, -97.0), (31.0, -97.0)], T0, T0 + timedelta(hours=3))


def test_fetch_forecast_rejected_request(monkeypatch):
    monkeypatch.setattr(om, "get_json", lambda *a, **k: {"__status__": 400, "reason": "out of range"})
    with pytest.raises(UpstreamError, match="out of range"):
        om.fetch_forecast([(30.0, -97.0)], T0, T0 + timedelta(hours=3))


def test_uses_customer_endpoint_when_api_key_set(monkeypatch, settings):
    seen = {}

    def fake(url, params, **kw):
        seen["url"], seen["params"] = url, params
        return [location_payload()]

    monkeypatch.setattr(om, "get_json", fake)
    settings.OPEN_METEO_API_KEY = "k-123"
    om._fetch_chunk([(40.0, -100.0)], [T0.date()])
    assert seen["url"] == om.CUSTOMER_URL and seen["params"]["apikey"] == "k-123"

    settings.OPEN_METEO_API_KEY = ""
    om._fetch_chunk([(40.0, -100.0)], [T0.date()])
    assert seen["url"] == om.URL and "apikey" not in seen["params"]


# --- browser fallback ------------------------------------------------------------------------


def _compact(payload):
    """What the frontend sends for one Open-Meteo location."""
    h = payload["hourly"]
    return {
        "units": payload["hourly_units"],
        "start": h["time"][0],
        "values": {v: h[v] for v in om.VARIABLES},
    }


POINTS = [(40.0, -100.0), (40.02, -100.01)]  # one 0.1° cell


def _rate_limited(*a, **k):
    raise om.UpstreamRateLimited(
        "Open-Meteo quota reached: Daily API request limit exceeded.", service="Open-Meteo"
    )


def test_rate_limited_server_asks_browser_for_exact_requests(monkeypatch):
    calls = []
    monkeypatch.setattr(om, "_fetch_chunk", lambda *a: (calls.append(a), _rate_limited())[1])
    with pytest.raises(om.WeatherNeeded) as info:
        om.fetch_forecast(POINTS, T0, T0 + timedelta(hours=5), browser_can_fetch=True)
    req = info.value.as_request()
    assert req["url"] == om.URL and req["params"]["wind_speed_unit"] == "mph"
    assert req["chunks"] == [
        {
            "latitude": "40.0000",
            "longitude": "-100.0000",
            "start_date": "2030-01-01",
            "end_date": "2030-01-01",
        }
    ]
    # The server stops trying for a while: the next request goes straight to the browser.
    with pytest.raises(om.WeatherNeeded):
        om.fetch_forecast(POINTS, T0, T0 + timedelta(hours=5), browser_can_fetch=True)
    assert len(calls) == 1


def test_without_browser_support_the_rate_limit_is_reported(monkeypatch):
    monkeypatch.setattr(om, "_fetch_chunk", _rate_limited)
    with pytest.raises(om.UpstreamRateLimited):
        om.fetch_forecast(POINTS, T0, T0 + timedelta(hours=5))


def test_browser_supplied_weather_is_used_and_never_cached(monkeypatch):
    server_calls = []
    monkeypatch.setattr(om, "_fetch_chunk", lambda *a: (server_calls.append(a), _rate_limited())[1])
    chunk = {
        "latitude": "40.0000",
        "longitude": "-100.0000",
        "locations": [_compact(location_payload(wind=[47.0] * 48))],
    }
    supplied = om.parse_supplied([chunk])
    fc = om.fetch_forecast(POINTS, T0, T0 + timedelta(hours=5), supplied=supplied, browser_can_fetch=True)
    assert fc.at(POINTS[0], T0 + timedelta(minutes=30)).wind_mph == pytest.approx(47.0)
    assert server_calls == []  # the supplied data covered everything
    # Supplied data stays with its request: the next caller is not served from it.
    with pytest.raises(om.WeatherNeeded):
        om.fetch_forecast(POINTS, T0, T0 + timedelta(hours=5), browser_can_fetch=True)
    assert len(server_calls) == 1


def test_supplied_data_goes_through_the_same_unit_checks():
    metric = location_payload(
        wind=[100.0] * 48,
        units={"wind_speed_10m": "km/h", "wind_gusts_10m": "km/h", "rain": "mm", "snowfall": "cm"},
    )
    supplied = om.parse_supplied([{"latitude": "40", "longitude": "-100", "locations": [_compact(metric)]}])
    first_hour = supplied[(40.0, -100.0)][T0.date()][T0]
    assert first_hour[0] == pytest.approx(62.1371)


@pytest.mark.parametrize(
    "chunks",
    [
        [{"latitude": "40,41", "longitude": "-100", "locations": [{}]}],  # mismatched lengths
        [{"latitude": "40", "longitude": "-100", "locations": [{"units": {}, "start": "x", "values": {}}]}],
        [
            {
                "latitude": "40",
                "longitude": "-100",
                "locations": [
                    _compact(
                        location_payload(
                            units={
                                "wind_speed_10m": "furlongs",
                                "wind_gusts_10m": "mph",
                                "rain": "inch",
                                "snowfall": "inch",
                            }
                        )
                    )
                ],
            }
        ],
        [{"longitude": "-100", "locations": []}],
        [{"latitude": "40", "longitude": "-100", "locations": []}] * (om.MAX_SUPPLIED_CHUNKS + 1),
    ],
)
def test_malformed_supplied_weather_is_rejected(chunks):
    with pytest.raises(ValueError):
        om.parse_supplied(chunks)


def test_browser_requests_are_merged_into_few_chunks(monkeypatch):
    """A partly filled cache must not explode into one tiny request per (cells, days) group."""
    monkeypatch.setattr(om, "_fetch_chunk", _rate_limited)
    points = [(40.0 + i * 0.1, -100.0) for i in range(150)]
    grid_cells = sorted({om.cell_of(p, 0.1) for p in points})
    for i, cell in enumerate(grid_cells):  # every other cell already has day 1 cached
        if i % 2:
            om.cache.set(om._cache_key(cell, T0.date()), {T0: (1.0, 1.0, 0.0, 0.0)}, 60)
    with pytest.raises(om.WeatherNeeded) as info:
        om.fetch_forecast(points, T0, T0 + timedelta(hours=30), browser_can_fetch=True)
    chunks = info.value.as_request()["chunks"]
    assert len(chunks) == 2  # 150 cells -> 100 + 50
    assert {(c["start_date"], c["end_date"]) for c in chunks} == {("2030-01-01", "2030-01-02")}
