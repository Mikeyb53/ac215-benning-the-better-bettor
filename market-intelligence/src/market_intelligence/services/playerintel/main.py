"""ASGI entrypoint for the playerintel container."""

from market_intelligence.api import create_app

app = create_app(service="playerintel")
