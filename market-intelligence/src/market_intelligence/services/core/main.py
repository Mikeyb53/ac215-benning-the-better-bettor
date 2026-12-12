"""ASGI entrypoint for the core container."""

from market_intelligence.api import create_app

app = create_app(service="core")
