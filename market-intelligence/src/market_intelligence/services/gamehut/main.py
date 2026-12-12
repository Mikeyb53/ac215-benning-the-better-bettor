"""ASGI entrypoint for the gamehut container."""

from market_intelligence.api import create_app

app = create_app(service="gamehut")
