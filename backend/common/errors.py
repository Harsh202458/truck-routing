"""Domain errors shared by the integrations and the API layer."""

from __future__ import annotations


class UpstreamError(Exception):
    """A third-party API (routing, geocoding, weather) failed or returned unusable data."""

    status_code = 502

    def __init__(self, message: str, *, service: str):
        super().__init__(message)
        self.service = service


class UpstreamTimeout(UpstreamError):
    status_code = 504


class UpstreamRateLimited(UpstreamError):
    status_code = 503


class TripError(Exception):
    """The request is valid JSON but cannot be planned (unroutable, too long, not found)."""

    status_code = 422
