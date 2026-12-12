import os

from market_intelligence.api import ServiceProfile, create_app

app = create_app(service=ServiceProfile(os.getenv("MI_SERVICE", "monolith")))
