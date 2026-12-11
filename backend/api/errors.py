"""Map domain and upstream errors to clean JSON API responses (never a stack trace)."""

from __future__ import annotations

import logging

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from common.errors import TripError, UpstreamError
from weather.open_meteo import WeatherNeeded

logger = logging.getLogger(__name__)


def exception_handler(exc, context):
    if isinstance(exc, WeatherNeeded):
        # Not an error: 202 = accepted, but the browser must fetch these forecasts and repeat the
        # request. A 2xx also keeps the browser console free of red network errors.
        return Response(
            {
                "error": "Weather data is needed from the browser.",
                "code": "weather_needed",
                "weather_request": exc.as_request(),
            },
            status=202,
        )
    if isinstance(exc, UpstreamError):
        logger.warning("Upstream %s failure: %s", exc.service, exc)
        return Response({"error": str(exc), "service": exc.service}, status=exc.status_code)
    if isinstance(exc, TripError):
        return Response({"error": str(exc)}, status=exc.status_code)
    if isinstance(exc, ValidationError):
        return Response({"error": _first_message(exc.detail), "fields": exc.detail}, status=400)
    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict) and "detail" in response.data:
        response.data = {"error": str(response.data["detail"])}
    if response is None:
        logger.exception("Unhandled API error", exc_info=exc)
        return Response({"error": "Something went wrong on our side. Please try again."}, status=500)
    return response


def _first_message(detail, path: str = "") -> str:
    """The first human-readable message in a (possibly nested) DRF error structure."""
    if isinstance(detail, dict):
        for key, value in detail.items():
            label = key if key != "non_field_errors" else ""
            return _first_message(value, f"{path}.{label}".strip(".") if label else path)
    if isinstance(detail, list) and detail:
        return _first_message(detail[0], path)
    text = str(detail)
    return f"{path.replace('_', ' ').capitalize()}: {text}" if path else text
