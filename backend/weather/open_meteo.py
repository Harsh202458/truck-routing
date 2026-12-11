"""Hourly weather from Open-Meteo (free, no API key), batched and cached.

* Points are snapped to a grid so near-identical points share one lookup. Open-Meteo counts every
  location in a batched request against its free quota (600/min, 10,000/day), so the grid adapts
  to keep one trip plan within ``CELL_BUDGET`` locations. Measured on real routes: trips of a few
  hundred miles keep 0.1° (~7 mi); Chicago -> Denver (three routes, ~3,500 route-miles) uses 0.25°,
  the global GFS model's own resolution. Only longer cross-country trips go coarser.
* Data is cached per (grid cell, UTC day) for 30 minutes; forecasts update hourly.
* Units come back as mph and inches. They are verified from ``hourly_units`` on every response
  and converted if the provider ever answers in metric.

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

from common.errors import UpstreamError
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

Cell = tuple[float, float]
# Per hour: (wind mph, gust mph, rain in/hr, snow in/hr)
HourValues = tuple[float, float, float, float]

_TO_INCH = {"inch": 1.0, "mm": 1 / 25.4, "cm": 1 / 2.54}
_TO_MPH = {"mp/h": 1.0, "mph": 1.0, "km/h": 0.621371, "m/s": 2.236936, "kn": 1.150779}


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
    points: Iterable[LatLon], start: datetime, end: datetime, budget: int = CELL_BUDGET
) -> Forecast:
    """Hourly forecast for every point, covering ``start`` to ``end`` plus one hour of margin."""
    points = list(points)
    end = end + timedelta(hours=1)  # precipitation reads the hour *after* an instant
    days = _days(start, end)
    grid = choose_grid(points, budget)
    cells = sorted({cell_of(p, grid) for p in points})

    hourly: dict[Cell, dict[datetime, HourValues]] = defaultdict(dict)
    missing: dict[tuple[date, ...], list[Cell]] = defaultdict(list)
    for cell in cells:
        need = []
        for day in days:
            cached = cache.get(_cache_key(cell, day))
            if cached is None:
                need.append(day)
            else:
                hourly[cell].update(cached)
        if need:
            missing[tuple(need)].append(cell)

    jobs = [
        (cell_group[i : i + CHUNK], need_days)
        for need_days, cell_group in missing.items()
        for i in range(0, len(cell_group), CHUNK)
    ]
    if jobs:
        logger.info(
            "Open-Meteo: fetching %d of %d cells (grid %.2f°) in %d request(s)",
            sum(len(j[0]) for j in jobs),
            len(cells),
            grid,
            len(jobs),
        )
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(jobs))) as pool:
            for result in pool.map(lambda job: _fetch_chunk(*job), jobs):
                for cell, by_day in result.items():
                    for day, values in by_day.items():
                        cache.set(_cache_key(cell, day), values, CACHE_S)
                        hourly[cell].update(values)
    return Forecast(dict(hourly), grid)


def _fetch_chunk(
    cells: Sequence[Cell], days: Sequence[date]
) -> dict[Cell, dict[date, dict[datetime, HourValues]]]:
    params = {
        "latitude": ",".join(f"{c[0]:.4f}" for c in cells),
        "longitude": ",".join(f"{c[1]:.4f}" for c in cells),
        "hourly": ",".join(VARIABLES),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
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
