"""ASGI entrypoint for the gameplan container."""

from market_intelligence.api import create_app

app = create_app(service="gameplan")
