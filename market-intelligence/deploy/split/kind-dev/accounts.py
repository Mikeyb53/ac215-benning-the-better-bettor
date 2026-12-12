"""Local read-only subscriber endpoint backed by the development database."""

import logging
from contextlib import asynccontextmanager, closing

from fastapi import FastAPI, HTTPException

from market_intelligence.services.core.accounts import install_subscriber_routes
from market_intelligence.shared.auth import verify_google_id_token
from market_intelligence.shared.config import Settings
from market_intelligence.shared.database import Database
from market_intelligence.shared.subscribers import SubscriberRepository

settings = Settings.from_env()
settings.validate_interactive()
database = Database(settings)
subscriber_repository = SubscriberRepository(database)


@asynccontextmanager
async def lifespan(_app):
    try:
        yield
    finally:
        database.close()


app = FastAPI(lifespan=lifespan)
app.state.settings = settings
app.state.token_verifier = verify_google_id_token
install_subscriber_routes(app, lambda: subscriber_repository)
app.router.routes[:] = [
    route for route in app.router.routes
    if getattr(route, "path", "") != "/api/v1/subscribers/signup"
]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ready")
def ready():
    try:
        with database.connection() as connection, closing(connection.cursor()) as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
            connection.rollback()
    except Exception as exc:
        logging.getLogger(__name__).exception("Development database readiness check failed")
        raise HTTPException(503, "Database is temporarily unavailable.") from exc
    return {"status": "ready"}


@app.get("/api/v1/config")
def config():
    return {"oauth_client_id": settings.oauth_client_id}
