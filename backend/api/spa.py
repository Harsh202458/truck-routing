"""Serve the built React app (frontend/dist/index.html) for every non-API path."""

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.views.decorators.cache import never_cache


@never_cache
def index(_request: HttpRequest) -> HttpResponse:
    page = settings.FRONTEND_DIST / "index.html"
    if not page.exists():
        return HttpResponse(
            "Frontend not built. Run `npm run build` in frontend/ (or use `npm run dev` on :5173).",
            status=503,
            content_type="text/plain",
        )
    return HttpResponse(page.read_bytes(), content_type="text/html; charset=utf-8")
