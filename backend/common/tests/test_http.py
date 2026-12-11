import httpx
import pytest

from common import http
from common.errors import UpstreamRateLimited


def _serve(monkeypatch, responses):
    """Answer successive requests with ``responses`` (status, json) and count the calls."""
    calls = []

    def handler(request):
        status, body = responses[min(len(calls), len(responses) - 1)]
        calls.append(request)
        return httpx.Response(status, json=body)

    monkeypatch.setattr(http, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    return calls


def test_quota_exhaustion_fails_fast_with_reason(monkeypatch):
    calls = _serve(monkeypatch, [(429, {"error": True, "reason": "Daily API request limit exceeded."})])
    with pytest.raises(UpstreamRateLimited, match="quota reached: Daily API request limit exceeded"):
        http.get_json("https://x.test", {}, service="Open-Meteo")
    assert len(calls) == 1  # no pointless retries


def test_minutely_limit_is_retried_then_reported(monkeypatch):
    calls = _serve(monkeypatch, [(429, {"reason": "Minutely API request limit exceeded."})])
    with pytest.raises(UpstreamRateLimited, match="try again in a minute"):
        http.get_json("https://x.test", {}, service="Open-Meteo", retries=2)
    assert len(calls) == 3


def test_retry_recovers_after_transient_429(monkeypatch):
    _serve(monkeypatch, [(429, {}), (200, {"ok": 1})])
    assert http.get_json("https://x.test", {}, service="S") == {"ok": 1}
