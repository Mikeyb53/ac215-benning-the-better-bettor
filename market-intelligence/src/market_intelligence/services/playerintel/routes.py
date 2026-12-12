"""Public Playerintel page and bounded injury-listing HTTP routes."""

from __future__ import annotations

import logging
from typing import Protocol
from urllib.parse import urlsplit

from fastapi import HTTPException, Query
from fastapi.responses import RedirectResponse

from market_intelligence.services.playerintel.policy import FEED_URL, NOTICE
from market_intelligence.shared.injury_extraction import (
    InjuryStatus,
)

logger = logging.getLogger(__name__)


class PlayerintelStore(Protocol):
    def list_injuries(
        self,
        *,
        player: str | None,
        team: str | None,
        status: str | None,
        limit: int,
        offset: int,
    ) -> list[dict]: ...


def install_routes(app, store):
    @app.get("/playerintel", include_in_schema=False)
    def page():
        target = app.state.settings.playerintel_frontend_url
        try:
            parsed = urlsplit(target or "")
        except ValueError:
            logger.warning("PlayerIntel frontend redirect URL is malformed")
            raise HTTPException(503, "PlayerIntel frontend location is invalid; verify PLAYERINTEL_FRONTEND_URL.") from None
        if not parsed.hostname or parsed.scheme not in {"https", "http"} or parsed.username or parsed.password:
            logger.warning("PlayerIntel frontend redirect is not configured with an absolute HTTP(S) URL")
            raise HTTPException(503, "PlayerIntel moved to the Better Bettor React app; configure PLAYERINTEL_FRONTEND_URL.")
        return RedirectResponse(target, headers={"Cache-Control": "no-store"})

    @app.get("/api/v1/playerintel/injuries")
    def injuries(
        player: str | None = Query(None, min_length=1, max_length=100),
        team: str | None = Query(None, min_length=1, max_length=100),
        status: InjuryStatus | None = None,
        limit: int = Query(25, ge=1, le=100),
        offset: int = Query(0, ge=0, le=10000),
    ):
        try:
            items = store().list_injuries(
                player=player,
                team=team,
                status=status.value if status else None,
                limit=limit + 1,
                offset=offset,
            )
        except Exception:
            logger.warning("Playerintel public listing unavailable")
            raise HTTPException(
                503,
                "Playerintel temporarily unavailable; verify migration 011 and reader grants.",
            ) from None
        return {
            "items": items[:limit],
            "has_more": len(items) > limit,
            "limit": limit,
            "offset": offset,
            "notice": NOTICE,
            "source": FEED_URL,
            "schedule": "00:00, 06:00, 12:00, 18:00 UTC",
        }
