"""Gametime staff and subscriber game/odds HTTP routes."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from market_intelligence.domain.gameday import (
    GamedayRepository,
    build_gameday,
)
from market_intelligence.shared.auth import (
    Principal,
    require_team_member,
)
from market_intelligence.shared.subscribers import require_subscriber

logger = logging.getLogger(__name__)


def install_routes(app, gameday_store):
    gametime = APIRouter()

    def gameday_read(operation):
        try:
            return operation(gameday_store())
        except HTTPException:
            raise
        except Exception:
            logger.warning("Gameday read unavailable")
            raise HTTPException(
                status_code=503,
                detail="Gameday intelligence is temporarily unavailable.",
            ) from None

    @gametime.get("/api/v1/gameday/games")
    def gameday_games(
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=100000),
        as_of: datetime | None = None,
        principal: Principal = Depends(require_team_member),
    ):
        now = datetime.now(timezone.utc)
        if as_of is not None and (as_of.tzinfo is None or as_of > now):
            raise HTTPException(status_code=422, detail="as_of must be a timezone-aware time no later than now.")
        as_of = as_of or now
        rows = gameday_read(
            lambda store: store.list_upcoming(as_of=as_of, limit=limit + 1, offset=offset)
        )
        return {
            "as_of": as_of, "items": rows[:limit], "limit": limit,
            "next_offset": offset + limit if len(rows) > limit and offset + limit <= 100000 else None,
            "truncated": len(rows) > limit and offset + limit > 100000,
        }

    @gametime.get("/api/v1/gameday/games/{game_id}")
    def gameday_game(
        game_id: str,
        budget: float = Query(default=100.0, ge=0.01, le=100000),
        principal: Principal = Depends(require_team_member),
    ):
        if not 1 <= len(game_id) <= 64:
            raise HTTPException(
                status_code=422, detail="game_id must contain 1 to 64 characters."
            )
        if not math.isfinite(budget):
            raise HTTPException(
                status_code=422, detail="budget must be finite and positive."
            )
        as_of = datetime.now(timezone.utc)

        def load(store: GamedayRepository):
            raw = store.load_game(game_id, as_of=as_of)
            if raw is None:
                raise HTTPException(status_code=404, detail="Eligible game not found.")
            return build_gameday(raw, as_of=as_of, budget=budget)

        return gameday_read(load)

    @gametime.get("/api/v1/subscribers/gameday/games")
    def subscriber_gameday_games(
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=100000),
        as_of: datetime | None = None,
        principal: Principal = Depends(require_subscriber),
    ):
        return gameday_games(limit=limit, offset=offset, as_of=as_of, principal=principal)

    @gametime.get("/api/v1/subscribers/gameday/games/{game_id}/odds-history")
    def subscriber_odds_history(
        game_id: str,
        limit: int = Query(default=200, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=100000),
        as_of: datetime | None = None,
        principal: Principal = Depends(require_subscriber),
    ):
        del principal
        if not 1 <= len(game_id) <= 64:
            raise HTTPException(
                status_code=422, detail="game_id must contain 1 to 64 characters."
            )
        now = datetime.now(timezone.utc)
        if as_of is not None and (as_of.tzinfo is None or as_of > now):
            raise HTTPException(
                status_code=422,
                detail="as_of must be timezone-aware and not in the future.",
            )
        cutoff = as_of or now
        rows = gameday_read(
            lambda store: store.quote_history(
                game_id,
                as_of=cutoff,
                now=now,
                limit=limit + 1,
                offset=offset,
            )
        )
        if rows is None:
            raise HTTPException(status_code=404, detail="Eligible game not found.")
        return {
            "as_of": cutoff,
            "items": rows[:limit],
            "next_offset": offset + limit
            if len(rows) > limit and offset + limit <= 100000
            else None,
            "truncated": len(rows) > limit and offset + limit > 100000,
        }

    @gametime.get("/api/v1/subscribers/gameday/games/{game_id}")
    def subscriber_gameday_game(
        game_id: str,
        budget: float = Query(default=100.0, ge=0.01, le=100000),
        principal: Principal = Depends(require_subscriber),
    ):
        return gameday_game(game_id=game_id, budget=budget, principal=principal)

    app.include_router(gametime)
