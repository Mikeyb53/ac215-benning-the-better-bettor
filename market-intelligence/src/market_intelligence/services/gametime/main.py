"""ASGI entrypoint for the gametime container."""

from market_intelligence.api import create_app

app = create_app(service="gametime")
