"""HTTP endpoints."""

from __future__ import annotations

from rest_framework.decorators import api_view, throttle_classes
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from routing.tomtom import geocode as tomtom_geocode

from .serializers import GeocodeSerializer, HeatmapSerializer, TripPlanSerializer
from .services import TripRequest, build_heatmap, plan_trip, resolve_place


class PlanThrottle(AnonRateThrottle):
    """Protects the routing/weather quotas: trip plans fan out to many upstream calls."""

    scope = "plan"


class GeocodeThrottle(AnonRateThrottle):
    scope = "geocode"


@api_view(["GET"])
def health(_request: Request) -> Response:
    return Response({"status": "ok"})


@api_view(["GET"])
@throttle_classes([GeocodeThrottle])
def geocode(request: Request) -> Response:
    params = GeocodeSerializer(data=request.query_params)
    params.is_valid(raise_exception=True)
    places = tomtom_geocode(params.validated_data["q"])
    return Response({"results": [{"label": p.label, "lat": p.lat, "lon": p.lon} for p in places]})


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def trip_plan(request: Request) -> Response:
    body = TripPlanSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    data = body.validated_data
    trip = TripRequest(
        origin=_place(data["origin"]),
        destination=_place(data["destination"]),
        departure=data["departure"],
        load_lbs=data["load_lbs"],
        weather=data.get("weather"),
        browser_can_fetch=_browser_can_fetch(request),
    )
    return Response(plan_trip(trip))


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def heatmap(request: Request) -> Response:
    body = HeatmapSerializer(data=request.data)
    body.is_valid(raise_exception=True)
    data = body.validated_data
    return Response(
        build_heatmap(
            data["routes"],
            data["departure"],
            data["load_lbs"],
            weather=data.get("weather"),
            browser_can_fetch=_browser_can_fetch(request),
        )
    )


def _browser_can_fetch(request: Request) -> bool:
    """Our frontend sends this header: it can fetch weather itself if the server is refused."""
    return request.headers.get("X-Client-Weather") == "1"


def _place(data: dict):
    return resolve_place(data["label"], data.get("lat"), data.get("lon"))
