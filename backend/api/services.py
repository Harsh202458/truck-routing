"""Trip planning: routes -> checkpoints -> weather at ETA -> risk -> recommendation."""

from __future__ import annotations

import string
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from common.errors import TripError
from risk.classify import assess
from risk.levels import RiskLevel
from risk.recommend import Recommendation, RouteSummary, ScoredSegment, recommend, summarize
from risk.sampling import (
    METERS_PER_MILE,
    Checkpoint,
    LatLon,
    cumulative_distances_m,
    haversine_m,
    sample_checkpoints,
)
from routing.tomtom import Place, RouteOption, geocode, route_options
from weather.corridor import corridor_cells
from weather.open_meteo import Forecast, Supplied, fetch_forecast

INTERVALS_MILES = (10, 25, 50)
DEFAULT_INTERVAL = 10
MAX_TRIP_MILES = 3000
MIN_TRIP_MILES = 0.5


@dataclass(frozen=True)
class TripRequest:
    origin: Place
    destination: Place
    departure: datetime
    load_lbs: float
    # Browser fallback for weather (see weather.open_meteo): data it fetched, and whether it can.
    weather: Supplied | None = None
    browser_can_fetch: bool = False


def resolve_place(label: str, lat: float | None, lon: float | None) -> Place:
    """Use coordinates from autocomplete when present; otherwise geocode the typed text."""
    if lat is not None and lon is not None:
        return Place(label=label or f"{lat:.4f}, {lon:.4f}", lat=lat, lon=lon)
    matches = geocode(label, limit=1)
    if not matches:
        raise TripError(f'Could not find "{label}". Try a city, address or ZIP code.')
    return matches[0]


def plan_trip(req: TripRequest) -> dict:
    origin: LatLon = (req.origin.lat, req.origin.lon)
    destination: LatLon = (req.destination.lat, req.destination.lon)
    if haversine_m(origin, destination) < MIN_TRIP_MILES * METERS_PER_MILE:
        raise TripError("Origin and destination are the same place.")
    if haversine_m(origin, destination) > MAX_TRIP_MILES * METERS_PER_MILE:
        raise TripError(f"Trips are limited to {MAX_TRIP_MILES:,} miles.")

    routes = route_options(origin, destination, req.departure, req.load_lbs)
    if not routes:
        raise TripError("No drivable truck route was found between these locations.")
    if routes[0].distance_m > MAX_TRIP_MILES * METERS_PER_MILE:
        raise TripError(f"Trips are limited to {MAX_TRIP_MILES:,} miles.")

    cumulative = [cumulative_distances_m(r.points) for r in routes]  # measured once per route
    checkpoints = {
        (ri, interval): sample_checkpoints(
            r.points,
            interval,
            total_duration_s=r.duration_s,
            time_profile=r.time_profile,
            total_length_m=r.distance_m,
            cumulative_m=cumulative[ri],
        )
        for ri, r in enumerate(routes)
        for interval in INTERVALS_MILES
    }
    latest_arrival = req.departure + timedelta(seconds=max(r.duration_s for r in routes))
    forecast = fetch_forecast(
        ((c.lat, c.lon) for cps in checkpoints.values() for c in cps),
        req.departure,
        latest_arrival,
        supplied=req.weather,
        browser_can_fetch=req.browser_can_fetch,
    )

    ids = list(string.ascii_uppercase[: len(routes)])
    out_routes = []
    summaries: dict[int, list[RouteSummary]] = {i: [] for i in INTERVALS_MILES}
    for ri, (rid, route) in enumerate(zip(ids, routes, strict=True)):
        by_interval = {}
        for interval in INTERVALS_MILES:
            cps_out, segments = _score_checkpoints(checkpoints[(ri, interval)], forecast, req)
            summary = summarize(rid, route.duration_s, segments)
            summaries[interval].append(summary)
            by_interval[str(interval)] = {"checkpoints": cps_out, "summary": _summary_json(summary)}
        out_routes.append(_route_json(rid, route, req.departure, by_interval))

    recommendations = {str(i): _recommendation_json(recommend(summaries[i])) for i in INTERVALS_MILES}

    notes = []
    if len(routes) < 3:
        notes.append(
            f"Only {len(routes)} distinct route{'s' if len(routes) != 1 else ''} exist for this trip; "
            "nearby alternatives would share almost all of their roads."
        )
    if any(r.source == "detour" for r in routes):
        notes.append(
            "Some alternatives were generated through a via-point because TomTom offered fewer than 3."
        )

    return {
        "origin": {"label": req.origin.label, "lat": req.origin.lat, "lon": req.origin.lon},
        "destination": {
            "label": req.destination.label,
            "lat": req.destination.lat,
            "lon": req.destination.lon,
        },
        "departure": req.departure.isoformat(),
        "load_lbs": req.load_lbs,
        "intervals": list(INTERVALS_MILES),
        "weather_grid_deg": forecast.grid_deg,
        "default_interval": DEFAULT_INTERVAL,
        "routes": out_routes,
        "recommendation": recommendations,
        "notes": notes,
    }


def _score_checkpoints(
    cps: list[Checkpoint], forecast: Forecast, req: TripRequest
) -> tuple[list[dict], list[ScoredSegment]]:
    out, segments = [], []
    for c in cps:
        eta = req.departure + timedelta(seconds=c.eta_offset_s)
        wx = forecast.at((c.lat, c.lon), eta)
        a = assess(wx.wind_mph, wx.rain_in_hr, wx.snow_in_hr, req.load_lbs)
        segments.append(ScoredSegment(a.level, c.segment_miles))
        out.append(
            {
                "index": c.index,
                "lat": round(c.lat, 5),
                "lon": round(c.lon, 5),
                "mile": round(c.mile, 1),
                "segment_miles": round(c.segment_miles, 2),
                "eta": eta.isoformat(),
                "wind_mph": round(wx.wind_mph, 1),
                "gust_mph": round(wx.gust_mph, 1),
                "rain_in_hr": round(wx.rain_in_hr, 3),
                "snow_in_hr": round(wx.snow_in_hr, 3),
                "level": a.level.value,
                "level_label": a.level.label,
                "load_adjusted": a.load_adjusted,
                "reason": a.reason,
            }
        )
    return out, segments


def _summary_json(s: RouteSummary) -> dict:
    return {
        "miles_by_level": {lvl.label: round(s.miles_by_level[lvl], 1) for lvl in RiskLevel},
        "no_travel_miles": round(s.no_travel_miles, 1),
        "severe_miles": round(s.severe_miles, 1),
        "high_miles": round(s.high_miles, 1),
        "avg_risk": round(s.avg_risk, 2),
        "max_level": s.max_level.value,
        "max_level_label": s.max_level.label,
    }


def _recommendation_json(r: Recommendation) -> dict:
    return {
        "route_id": r.route_id,
        "ranking": r.ranking,
        "reason": r.reason,
        "all_routes_blocked": r.all_routes_blocked,
        "warnings": r.warnings,
    }


def _route_json(rid: str, r: RouteOption, departure: datetime, by_interval: dict) -> dict:
    return {
        "id": rid,
        "source": r.source,
        "distance_miles": round(r.distance_m / METERS_PER_MILE, 1),
        "duration_s": round(r.duration_s),
        "traffic_delay_s": round(r.traffic_delay_s),
        "arrival": (departure + timedelta(seconds=r.duration_s)).isoformat(),
        "geometry": [[round(lon, 5), round(lat, 5)] for lat, lon in r.display_points()],
        "intervals": by_interval,
    }


HEATMAP_HOURS = 48


def build_heatmap(
    routes: list[list[LatLon]],
    departure: datetime,
    load_lbs: float,
    *,
    weather: Supplied | None = None,
    browser_can_fetch: bool = False,
) -> dict:
    """Corridor grid x 49 frames: departure +0 h ... +48 h.

    Frames are anchored at the exact departure time (not the whole UTC hour, which in
    half-hour time zones would put "+0 h" before departure). Each frame holds, per cell, the
    risk level (same rules and load as checkpoints), wind, rain and snow, read exactly as for
    checkpoints: wind interpolated to the instant, precipitation for the hour being driven.
    """
    grid, cells = corridor_cells(routes)
    start = departure.astimezone(UTC).replace(second=0, microsecond=0)
    hours = [start + timedelta(hours=h) for h in range(HEATMAP_HOURS + 1)]
    forecast = fetch_forecast(
        cells,
        hours[0],
        hours[-1],
        budget=max(len(cells), 1),
        supplied=weather,
        browser_can_fetch=browser_can_fetch,
    )

    risk, wind, rain, snow = [], [], [], []
    for hour in hours:
        r_row, w_row, ra_row, s_row = [], [], [], []
        for cell in cells:
            wx = forecast.at(cell, hour)
            r_row.append(int(assess(wx.wind_mph, wx.rain_in_hr, wx.snow_in_hr, load_lbs).level))
            w_row.append(round(wx.wind_mph, 1))
            ra_row.append(round(wx.rain_in_hr, 3))
            s_row.append(round(wx.snow_in_hr, 3))
        risk.append(r_row)
        wind.append(w_row)
        rain.append(ra_row)
        snow.append(s_row)

    return {
        "start": start.isoformat(),
        "hours": [h.isoformat() for h in hours],
        "grid_deg": grid,
        "cells": [[lon, lat] for lat, lon in cells],
        "risk": risk,
        "wind_mph": wind,
        "rain_in_hr": rain,
        "snow_in_hr": snow,
    }
