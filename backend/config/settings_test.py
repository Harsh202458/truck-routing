"""Settings for the test suite: debug-safe defaults, no real API keys."""

import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key")
os.environ.setdefault("TOMTOM_API_KEY", "test-key")

from .settings import *  # noqa: E402,F403
