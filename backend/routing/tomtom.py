"""TomTom truck routing and geocoding.

Route options:

1. Ask TomTom for the fastest truck route plus up to two alternatives (``maxAlternatives=2``).
2. If fewer than three distinct routes come back, build detours through via-points placed beside
   the trip's midpoint and keep each one only if it is genuinely different (<85% shared road with
   every route already chosen) and not absurdly long (<=1.6x the fastest time).
3. If three distinct routes still cannot be found (typically very short trips), return what exists;
   the API reports this in ``notes``.
"""

from __future__ import annotations

import hashlib
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache

from common.errors import TripError, UpstreamError
from common.http import get_json
from risk.sampling import LatLon, haversine_m

from .geometry import offset_midpoint, overlap_fraction, simplify

logger = logging.getLogger(__name__)

SERVICE = "TomTom"
ROUTING_URL = "https://api.tomtom.com/routing/1/calculateRoute/{locations}/json"
SEARCH_URL = "https://api.tomtom.com/search/2/search/{query}.json"

LBS_PER_KG = 2.20462
# Assumed empty weight of a typical tractor-trailer; TomTom wants *gross* vehicle weight.
TRUCK_TARE_LBS = 35_000

TARGET_ROUTES = 3
MAX_SHARED_FRACTION = 0.85
MAX_DETOUR_TIME_RATIO = 1.6
DETOUR_OFFSETS = (0.2, -0.2, 0.35, -0.35)
MIN_DETOUR_TRIP_M = 8_000  # below ~5 mi there is no meaningful alternative to invent

ROUTE_CACHE_S = 10 * 60
GEOCODE_CACHE_S = 24 * 60 * 60


@dataclass
class RouteOption:
    points: list[LatLon]
    distance_m: float
    duration_s: float
    traffic_delay_s: float
    time_profile: list[tuple[float, float]]
    source: str = "tomtom"  # "tomtom" or "detour"
    via: LatLon | None = None
    notes: list[str] = field(default_factory=list)
    # Simplified copy for drawing (filled in once per cached route; see ``display_points``).
    simplified: list[LatLon] | None = None

    def display_points(self) -> list[LatLon]:
        """Geometry simplified to ~40 m for the map, computed once and kept with the route."""
        if self.simplified is None:
            self.simplified = simplify(self.points)
        return self.simplified


def _api_key() -> str:
    key = settings.TOMTOM_API_KEY
    if not key:
        raise UpstreamError("TomTom API key is not configured on the server", service=SERVICE)
    return key


def _fmt(p: LatLon) -> str:
    return f"{p[0]:.6f},{p[1]:.6f}"


def _depart_param(departure: datetime) -> str:
    # TomTom rejects departure times in the past; anything within the next minute is "now".
    if departure <= datetime.now(UTC) + timedelta(minutes=1):
        return "now"
    return departure.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"


def gross_weight_kg(load_lbs: float) -> int:
    return round((TRUCK_TARE_LBS + load_lbs) / LBS_PER_KG)


def parse_route(raw: dict[str, Any], source: str = "tomtom", via: LatLon | None = None) -> RouteOption:
    points: list[LatLon] = []
    for leg in raw.get("legs", []):
        leg_points = [(p["latitude"], p["longitude"]) for p in leg.get("points", [])]
        if points and leg_points and leg_points[0] == points[-1]:
            leg_points = leg_points[1:]
        points.extend(leg_points)
    summary = raw.get("summary", {})
    distance_m = float(summary.get("lengthInMeters", 0))
    duration_s = float(summary.get("travelTimeInSeconds", 0))
    if len(points) < 2 or distance_m <= 0:
        raise UpstreamError("TomTom returned a route without geometry", service=SERVICE)

    profile = [(0.0, 0.0)]
    for ins in raw.get("guidance", {}).get("instructions", []):
        d, t = ins.get("routeOffsetInMeters"), ins.get("travelTimeInSeconds")
        if d is None or t is None:
            continue
        if d > profile[-1][0] and t >= profile[-1][1]:
            profile.append((float(d), float(t)))
    if profile[-1][0] < distance_m:
        profile.append((distance_m, duration_s))

    return RouteOption(
        points=points,
        distance_m=distance_m,
        duration_s=duration_s,
        traffic_delay_s=float(summary.get("trafficDelayInSeconds", 0)),
        time_profile=profile,
        source=source,
        via=via,
    )


def _calculate(
    locations: list[LatLon], departure: datetime, load_lbs: float, alternatives: int
) -> list[dict]:
    params = {
        "key": _api_key(),
        "travelMode": "truck",
        "vehicleCommercial": "true",
        "vehicleWeight": gross_weight_kg(load_lbs),
        "routeType": "fastest",
        "traffic": "true",
        "departAt": _depart_param(departure),
        "instructionsType": "coded",
        "routeRepresentation": "polyline",
    }
    if alternatives > 0:
        # TomTom rejects alternativeType unless maxAlternatives > 0 (as on detour requests).
        params["maxAlternatives"] = alternatives
        params["alternativeType"] = "anyRoute"
    url = ROUTING_URL.format(locations=":".join(_fmt(p) for p in locations))
    body = get_json(url, params, service=SERVICE, passthrough_statuses=frozenset({400, 404}))
    if "__status__" in body:
        code = (body.get("detailedError") or {}).get("code", "")
        if code in {"MAP_MATCHING_FAILURE", "NO_ROUTE_FOUND"} or body["__status__"] == 404:
            raise TripError("No drivable truck route was found between these locations.")
        message = (body.get("detailedError") or {}).get("message", "bad request")
        raise UpstreamError(f"TomTom could not plan this route: {message}", service=SERVICE)
    routes = body.get("routes") or []
    if not routes:
        raise TripError("No drivable truck route was found between these locations.")
    return routes


def _is_distinct(candidate: RouteOption, chosen: list[RouteOption]) -> bool:
    return all(overlap_fraction(candidate.points, c.points) < MAX_SHARED_FRACTION for c in chosen)


def route_options(
    origin: LatLon, destination: LatLon, departure: datetime, load_lbs: float
) -> list[RouteOption]:
    """Up to three distinct truck routes, fastest first. Results are cached for ten minutes."""
    cache_key = (
        "routes:"
        + hashlib.sha1(
            json.dumps(
                [_fmt(origin), _fmt(destination), _depart_param(departure)[:15], round(load_lbs / 500)]
            ).encode()
        ).hexdigest()
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    # TomTom's own alternatives are distinct by construction (each reports a deviation point).
    chosen = [parse_route(r) for r in _calculate([origin, destination], departure, load_lbs, alternatives=2)]

    if len(chosen) < TARGET_ROUTES and haversine_m(origin, destination) >= MIN_DETOUR_TRIP_M:
        chosen.extend(_detours(origin, destination, departure, load_lbs, chosen))

    chosen.sort(key=lambda r: r.duration_s)
    for route in chosen:
        route.display_points()  # simplify before caching, so repeat plans reuse it
    cache.set(cache_key, chosen, ROUTE_CACHE_S)
    return chosen


def _detours(
    origin: LatLon, destination: LatLon, departure: datetime, load_lbs: float, chosen: list[RouteOption]
) -> list[RouteOption]:
    vias = [offset_midpoint(origin, destination, f) for f in DETOUR_OFFSETS]

    def attempt(via: LatLon) -> RouteOption | None:
        try:
            raw = _calculate([origin, via, destination], departure, load_lbs, alternatives=0)
        except (TripError, UpstreamError) as exc:  # a via-point in a lake or on a closed road is fine to skip
            logger.info("Detour via %s skipped: %s", via, exc)
            return None
        return parse_route(raw[0], source="detour", via=via)

    with ThreadPoolExecutor(max_workers=len(vias)) as pool:
        candidates = [c for c in pool.map(attempt, vias) if c is not None]

    fastest = min(r.duration_s for r in chosen)
    added: list[RouteOption] = []
    for cand in sorted(candidates, key=lambda r: r.duration_s):
        if len(chosen) + len(added) >= TARGET_ROUTES:
            break
        if cand.duration_s > fastest * MAX_DETOUR_TIME_RATIO:
            continue
        if _is_distinct(cand, chosen + added):
            added.append(cand)
    return added


@dataclass(frozen=True)
class Place:
    label: str
    lat: float
    lon: float


def geocode(query: str, limit: int = 6) -> list[Place]:
    """Address / place autocomplete for the US and Canada."""
    query = " ".join(query.split())
    if len(query) < 2:
        return []
    cache_key = "geo:" + hashlib.sha1(f"{query.lower()}|{limit}".encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    params = {
        "key": _api_key(),
        "limit": limit,
        "countrySet": "US,CA",
        "typeahead": "true",
        "language": "en-US",
    }
    body = get_json(SEARCH_URL.format(query=quote(query, safe="")), params, service=SERVICE)
    places: list[Place] = []
    seen: set[str] = set()
    for r in body.get("results", []):
        pos = r.get("position") or {}
        addr = r.get("address") or {}
        name = (r.get("poi") or {}).get("name")
        label = addr.get("freeformAddress") or ""
        if name and name not in label:
            label = f"{name}, {label}"
        if not label or "lat" not in pos or "lon" not in pos or label in seen:
            continue
        seen.add(label)
        places.append(Place(label=label, lat=float(pos["lat"]), lon=float(pos["lon"])))
    cache.set(cache_key, places, GEOCODE_CACHE_S)
    return places
