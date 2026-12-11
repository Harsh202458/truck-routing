"""Hourly weather from Open-Meteo (free, no API key), batched and cached.

* Points are snapped to a grid so near-identical points share one lookup. Open-Meteo counts every
  location in a batched request against its free quota (600/min, 10,000/day), so the grid adapts
  to keep one trip plan within ``CELL_BUDGET`` locations. Measured on real routes: trips of a few
  hundred miles keep 0.1° (~7 mi); Chicago -> Denver (three routes, ~3,500 route-miles) uses 0.25°,
  the global GFS model's own resolution. Only longer cross-country trips go coarser.
* Data is cached per (grid cell, UTC day) for 30 minutes; forecasts update hourly.
* Units come back as mph and inches. They are verified from ``hourly_units`` on every response
  and converted if the provider ever answers in metric.
* Browser fallback: Open-Meteo's free quota is per IP address, and on shared hosting other tenants
  can use it up. When the server is refused and the caller says its browser can fetch weather,
  ``fetch_forecast`` raises ``WeatherNeeded`` listing the exact requests to make. The browser makes
  them (with its own quota) and repeats the API call with the results attached as ``supplied``.
  Supplied data is used for that one request only and is never cached, so one visitor can never
  change another visitor's weather. All risk logic still runs here, on the server.

Reading a value at an instant ``t``:

* Wind and gusts are instantaneous, so they are linearly interpolated between the hours either
  side of ``t``.
* Rain and snowfall are hourly *totals labelled at the end of the hour*, i.e. the value stamped
  ``H`` fell during ``(H-1h, H]``. The rate the truck drives through at ``t`` is therefore the value
  stamped at the next whole hour after ``t``; a total over one hour is a rate in inches per hour.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from django.conf import settings
from django.core.cache import cache

from common.errors import UpstreamError, UpstreamRateLimited
from common.http import get_json
from risk.sampling import LatLon

logger = logging.getLogger(__name__)

SERVICE = "Open-Meteo"
URL = "https://api.open-meteo.com/v1/forecast"
# With an API key (Open-Meteo's paid "customer" plans) the quota belongs to the key instead of the
# server's IP address, which on shared hosting is used up by other tenants.
CUSTOMER_URL = "https://customer-api.open-meteo.com/v1/forecast"
GRID_STEPS_DEG = (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5)
CELL_BUDGET = 250
CHUNK = 100
MAX_PARALLEL = 3
CACHE_S = 30 * 60
VARIABLES = ("wind_speed_10m", "wind_gusts_10m", "rain", "snowfall")
# Query parameters shared by every forecast request (server and browser).
COMMON_PARAMS = {
    "hourly": ",".join(VARIABLES),
    "wind_speed_unit": "mph",
    "precipitation_unit": "inch",
    "timezone": "GMT",
}
# After the server is rate-limited, skip straight to the browser fallback for a while.
SERVER_BLOCKED_KEY = "wx:server-blocked"
SERVER_BLOCKED_S = 10 * 60
# Limits on browser-supplied data (a trip needs at most ~250 cells x ~4 days).
MAX_SUPPLIED_CHUNKS = 30
MAX_SUPPLIED_CELLS = 1500
MAX_SUPPLIED_HOURS = 24 * 17

Cell = tuple[float, float]
# Per hour: (wind mph, gust mph, rain in/hr, snow in/hr)
HourValues = tuple[float, float, float, float]
ByDay = dict[date, dict[datetime, HourValues]]
Supplied = dict[Cell, ByDay]
Job = tuple[list[Cell], tuple[date, ...]]

_TO_INCH = {"inch": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54}
_TO_MPH = {"mp/h": 1.0, "mph": 1.0, "km/h": 0.621371, "m/s": 2.236936, "kn": 1.150779}


class WeatherNeeded(Exception):  # noqa: N818 - a signal to the browser, not a failure
    """The server could not get some forecasts; the browser should fetch these and retry."""

    def __init__(self, jobs: Sequence[Job]):
        super().__init__("Weather data must be fetched by the browser")
        self.jobs = list(jobs)

    def as_request(self) -> dict:
        """Exactly what the browser should GET from Open-Meteo, one entry per request."""
        return {
            "url": URL,
            "params": COMMON_PARAMS,
            "chunks": [
                {
                    **_location_params(cells),
                    "start_date": min(days).isoformat(),
                    "end_date": max(days).isoformat(),
                }
                for cells, days in self.jobs
            ],
        }


def _location_params(cells: Sequence[Cell]) -> dict[str, str]:
    return {
        "latitude": ",".join(f"{c[0]:.4f}" for c in cells),
        "longitude": ",".join(f"{c[1]:.4f}" for c in cells),
    }


@dataclass(frozen=True)
class WeatherSample:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float


def cell_of(point: LatLon, grid_deg: float) -> Cell:
    """Centre of the grid cell containing ``point``. Cache keys use this centre, so cells that
    coincide across grid sizes share cached data."""
    return (round(round(point[0] / grid_deg) * grid_deg, 4), round(round(point[1] / grid_deg) * grid_deg, 4))


def choose_grid(points: Sequence[LatLon], budget: int = CELL_BUDGET) -> float:
    """The finest grid that keeps the number of distinct cells within ``budget``."""
    for grid in GRID_STEPS_DEG:
        if len({cell_of(p, grid) for p in points}) <= budget:
            return grid
    return GRID_STEPS_DEG[-1]


def _floor_hour(t: datetime) -> datetime:
    return t.astimezone(UTC).replace(minute=0, second=0, microsecond=0)


def _cache_key(cell: Cell, day: date) -> str:
    return f"wx:{cell[0]:.4f}:{cell[1]:.4f}:{day.isoformat()}"


class Forecast:
    """Hourly values for a set of grid cells, queryable at any point and instant in range."""

    def __init__(self, hourly: dict[Cell, dict[datetime, HourValues]], grid_deg: float):
        self._hourly = hourly
        self.grid_deg = grid_deg

    def _hour(self, cell: Cell, when: datetime) -> HourValues:
        try:
            return self._hourly[cell][when]
        except KeyError:
            raise UpstreamError(
                f"No forecast available for {when:%Y-%m-%d %H:%M} UTC at {cell[0]:.1f}, {cell[1]:.1f}",
                service=SERVICE,
            ) from None

    def at(self, point: LatLon, when: datetime) -> WeatherSample:
        cell = cell_of(point, self.grid_deg)
        when = when.astimezone(UTC)
        h0 = _floor_hour(when)
        frac = (when - h0).total_seconds() / 3600
        v0 = self._hour(cell, h0)
        v1 = self._hour(cell, h0 + timedelta(hours=1)) if frac > 0 else v0
        precip = self._hour(cell, h0 + timedelta(hours=1))
        return WeatherSample(
            wind_mph=v0[0] + (v1[0] - v0[0]) * frac,
            gust_mph=v0[1] + (v1[1] - v0[1]) * frac,
            rain_in_hr=precip[2],
            snow_in_hr=precip[3],
        )

    def hour_values(self, point: LatLon, hour: datetime) -> HourValues:
        """Raw values for one whole hour (used by the heatmap)."""
        return self._hour(cell_of(point, self.grid_deg), _floor_hour(hour))


def _days(start: datetime, end: datetime) -> list[date]:
    first, last = start.astimezone(UTC).date(), end.astimezone(UTC).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def fetch_forecast(
    points: Iterable[LatLon],
    start: datetime,
    end: datetime,
    budget: int = CELL_BUDGET,
    *,
    supplied: Supplied | None = None,
    browser_can_fetch: bool = False,
) -> Forecast:
    """Hourly forecast for every point, covering ``start`` to ``end`` plus one hour of margin.

    Lookup order per (cell, day): server cache, then ``supplied`` (browser data for this request),
    then Open-Meteo from the server. If the server is rate-limited and ``browser_can_fetch``,
    raises ``WeatherNeeded`` for whatever is still missing.
    """
    points = list(points)
    end = end + timedelta(hours=1)  # precipitation reads the hour *after* an instant
    days = _days(start, end)
    grid = choose_grid(points, budget)
    cells = sorted({cell_of(p, grid) for p in points})

    hourly: dict[Cell, dict[datetime, HourValues]] = defaultdict(dict)
    jobs = _missing_jobs(cells, days, supplied or {}, hourly)
    if not jobs:
        return Forecast(dict(hourly), grid)

    server_allowed = not browser_can_fetch or (
        settings.WEATHER_SERVER_FETCH and not cache.get(SERVER_BLOCKED_KEY)
    )
    if server_allowed:
        logger.info(
            "Open-Meteo: fetching %d of %d cells (grid %.2f°) in %d request(s)",
            sum(len(j[0]) for j in jobs),
            len(cells),
            grid,
            len(jobs),
        )
        try:
            with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(jobs))) as pool:
                for result in pool.map(lambda job: _fetch_chunk(*job), jobs):
                    for cell, by_day in result.items():
                        for day, values in by_day.items():
                            cache.set(_cache_key(cell, day), values, CACHE_S)
                            hourly[cell].update(values)
            return Forecast(dict(hourly), grid)
        except UpstreamRateLimited:
            if not browser_can_fetch:
                raise
            logger.warning("Open-Meteo refused the server; asking the browser to fetch weather")
            cache.set(SERVER_BLOCKED_KEY, True, SERVER_BLOCKED_S)
            jobs = _missing_jobs(cells, days, supplied or {}, hourly)  # some chunks may have landed
    raise WeatherNeeded(_merge_jobs(jobs))


def _merge_jobs(jobs: Sequence[Job]) -> list[Job]:
    """One block for the browser: every missing cell over the whole missing date range.

    A partly filled cache splits cells into many small (cells, days) groups; re-fetching a few
    cached days is far cheaper for the browser than dozens of tiny requests.
    """
    cells = sorted({c for group, _ in jobs for c in group})
    all_days = sorted({d for _, days in jobs for d in days})
    span = tuple(all_days[0] + timedelta(days=i) for i in range((all_days[-1] - all_days[0]).days + 1))
    return [(cells[i : i + CHUNK], span) for i in range(0, len(cells), CHUNK)]


def _missing_jobs(
    cells: Sequence[Cell], days: Sequence[date], supplied: Supplied, hourly: dict[Cell, dict]
) -> list[Job]:
    """Fill ``hourly`` from cache and supplied data; return request chunks for what is missing."""
    missing: dict[tuple[date, ...], list[Cell]] = defaultdict(list)
    for cell in cells:
        need = []
        for day in days:
            values = cache.get(_cache_key(cell, day))
            if values is None:
                values = supplied.get(cell, {}).get(day)
            if values is None:
                need.append(day)
            else:
                hourly[cell].update(values)
        if need:
            missing[tuple(need)].append(cell)
    return [
        (group[i : i + CHUNK], need_days)
        for need_days, group in missing.items()
        for i in range(0, len(group), CHUNK)
    ]


def _fetch_chunk(
    cells: Sequence[Cell], days: Sequence[date]
) -> dict[Cell, dict[date, dict[datetime, HourValues]]]:
    params = {
        **_location_params(cells),
        **COMMON_PARAMS,
        "start_date": min(days).isoformat(),
        "end_date": max(days).isoformat(),
    }
    url = URL
    if settings.OPEN_METEO_API_KEY:
        url = CUSTOMER_URL
        params["apikey"] = settings.OPEN_METEO_API_KEY
    body = get_json(url, params, service=SERVICE, passthrough_statuses=frozenset({400}))
    if isinstance(body, dict) and "__status__" in body:
        raise UpstreamError(
            f"Weather forecast unavailable: {body.get('reason', 'request rejected')}", service=SERVICE
        )
    items = body if isinstance(body, list) else [body]
    if len(items) != len(cells):
        raise UpstreamError("Weather service returned an unexpected number of locations", service=SERVICE)
    return {cell: parse_location(item) for cell, item in zip(cells, items, strict=True)}


def _num(values: list, i: int) -> float:
    v = values[i] if i < len(values) else None
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return 0.0
    return max(0.0, float(v))


def parse_location(item: dict) -> dict[date, dict[datetime, HourValues]]:
    """Turn one Open-Meteo location payload into ``{day: {hour: values}}`` in mph and in/hr."""
    try:
        units = item["hourly_units"]
        hourly = item["hourly"]
        times = hourly["time"]
        wind_k = _TO_MPH[units["wind_speed_10m"]]
        gust_k = _TO_MPH[units["wind_gusts_10m"]]
        rain_k = _TO_INCH[units["rain"]]
        snow_k = _TO_INCH[units["snowfall"]]
        series = [hourly[v] for v in VARIABLES]
    except (KeyError, TypeError) as exc:
        raise UpstreamError(f"Weather response was missing {exc}", service=SERVICE) from None

    out: dict[date, dict[datetime, HourValues]] = defaultdict(dict)
    for i, stamp in enumerate(times):
        hour = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
        out[hour.date()][hour] = (
            _num(series[0], i) * wind_k,
            _num(series[1], i) * gust_k,
            _num(series[2], i) * rain_k,
            _num(series[3], i) * snow_k,
        )
    return dict(out)


def parse_supplied(chunks: Sequence[dict]) -> Supplied:
    """Validate browser-fetched weather and convert it like a server response.

    Each chunk echoes the ``latitude``/``longitude`` strings of a ``WeatherNeeded`` request and
    carries one compact entry per location: ``{"units": hourly_units, "start": first hour,
    "values": {variable: [hourly values]}}``. Raises ``ValueError`` with a readable message.
    """
    if len(chunks) > MAX_SUPPLIED_CHUNKS:
        raise ValueError("Too many weather chunks.")
    out: Supplied = {}
    for chunk in chunks:
        try:
            lats = [float(v) for v in str(chunk["latitude"]).split(",")]
            lons = [float(v) for v in str(chunk["longitude"]).split(",")]
            locations = chunk["locations"]
        except (KeyError, TypeError, ValueError):
            raise ValueError("Each weather chunk needs latitude, longitude and locations.") from None
        if not (len(lats) == len(lons) == len(locations)) or not isinstance(locations, list):
            raise ValueError("Weather chunk has mismatched locations.")
        for lat, lon, loc in zip(lats, lons, locations, strict=True):
            out[(round(lat, 4), round(lon, 4))] = _parse_compact(loc)
            if len(out) > MAX_SUPPLIED_CELLS:
                raise ValueError("Too many weather locations.")
    return out


def _parse_compact(loc: object) -> ByDay:
    try:
        assert isinstance(loc, dict)
        first = datetime.fromisoformat(str(loc["start"]))
        values = loc["values"]
        series = [values[v] for v in VARIABLES]
        assert all(isinstance(s, list) for s in series)
        n = len(series[0])
        assert 0 < n <= MAX_SUPPLIED_HOURS and all(len(s) == n for s in series)
        times = [(first + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)]
        item = {
            "hourly_units": loc["units"],
            "hourly": {"time": times, **dict(zip(VARIABLES, series, strict=True))},
        }
        return parse_location(item)
    except (AssertionError, KeyError, TypeError, ValueError, UpstreamError):
        raise ValueError("Weather data from the browser is malformed.") from None
