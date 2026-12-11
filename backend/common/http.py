"""A small JSON-over-HTTP helper with timeouts, bounded retries and typed errors."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from .errors import UpstreamError, UpstreamRateLimited, UpstreamTimeout

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
RETRY_STATUSES = {429, 500, 502, 503, 504}

_client: httpx.Client | None = None


def client() -> httpx.Client:
    """One pooled client per process (connection reuse matters for batched weather calls)."""
    global _client
    if _client is None:
        _client = httpx.Client(timeout=DEFAULT_TIMEOUT, headers={"User-Agent": "truck-routing/1.0"})
    return _client


def get_json(
    url: str,
    params: dict[str, Any],
    *,
    service: str,
    retries: int = 2,
    backoff_s: float = 0.6,
    passthrough_statuses: frozenset[int] = frozenset(),
) -> Any:
    """GET ``url`` and return decoded JSON.

    Retries transient failures (timeouts, connection errors, 429 and 5xx) with exponential
    backoff. Statuses in ``passthrough_statuses`` are returned to the caller as
    ``{"__status__": code, **body}`` so it can map provider-specific errors itself.
    """
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(backoff_s * 2 ** (attempt - 1))
        try:
            resp = client().get(url, params=params)
        except httpx.TimeoutException as exc:
            last_exc = UpstreamTimeout(f"{service} did not respond in time", service=service)
            logger.info("%s timeout (attempt %d): %s", service, attempt + 1, exc)
            continue
        except httpx.HTTPError as exc:
            last_exc = UpstreamError(f"Could not reach {service}", service=service)
            logger.info("%s connection error (attempt %d): %s", service, attempt + 1, exc)
            continue

        if resp.status_code in passthrough_statuses:
            body = _safe_json(resp)
            return {"__status__": resp.status_code, **(body if isinstance(body, dict) else {})}
        if resp.status_code in RETRY_STATUSES:
            if resp.status_code == 429:
                reason = _reason(resp)
                logger.warning(
                    "%s rate limit (attempt %d): %s", service, attempt + 1, reason or "no reason given"
                )
                if reason and _is_quota(reason):
                    # Hourly/daily quota: retrying in seconds cannot help, so fail fast and say why.
                    raise UpstreamRateLimited(f"{service} quota reached: {reason}", service=service)
                last_exc = UpstreamRateLimited(
                    f"{service} is rate-limiting requests; please try again in a minute", service=service
                )
            else:
                last_exc = UpstreamError(f"{service} returned HTTP {resp.status_code}", service=service)
            continue
        if resp.status_code >= 400:
            raise UpstreamError(f"{service} rejected the request (HTTP {resp.status_code})", service=service)

        body = _safe_json(resp)
        if body is None:
            raise UpstreamError(f"{service} returned an invalid response", service=service)
        return body

    assert last_exc is not None
    raise last_exc


def _reason(resp: httpx.Response) -> str | None:
    """Provider's explanation for a rejection, e.g. Open-Meteo's ``{"reason": "Daily API request
    limit exceeded..."}``; ``None`` when the body has none."""
    body = _safe_json(resp)
    reason = body.get("reason") if isinstance(body, dict) else None
    return str(reason)[:200] if reason else None


def _is_quota(reason: str) -> bool:
    lowered = reason.lower()
    return "hourly" in lowered or "daily" in lowered or "monthly" in lowered


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except ValueError:
        return None
