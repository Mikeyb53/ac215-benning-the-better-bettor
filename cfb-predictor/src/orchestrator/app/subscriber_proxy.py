"""Narrow same-origin proxy for the Market Intelligence subscriber endpoints."""

import asyncio
import logging
from uuid import UUID
from urllib.parse import quote

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from google.auth.exceptions import GoogleAuthError

from . import clients, config

log = logging.getLogger("orchestrator")


async def subscriber_proxy(path: str, request: Request):
    if not config.SUBSCRIBER_API_URL:
        raise HTTPException(503, "Subscriber sign-in is not configured.")
    headers = {}
    authorization = request.headers.get("authorization")
    if authorization:
        headers["Authorization"] = authorization
    content_type = request.headers.get("content-type")
    if content_type:
        headers["Content-Type"] = content_type
    try:
        if config.SUBSCRIBER_SERVICE_AUTH:
            identity = await asyncio.to_thread(clients._id_token, config.SUBSCRIBER_API_URL)
            headers["X-Serverless-Authorization"] = f"Bearer {identity}"
        async with httpx.AsyncClient(timeout=clients.TIMEOUT) as client:
            upstream = await client.request(
                request.method, f"{config.SUBSCRIBER_API_URL}{path}",
                headers=headers,
                content=await request.body(),
                params=request.query_params,
            )
        return JSONResponse(upstream.json(), status_code=upstream.status_code, headers={"Cache-Control": "no-store"})
    except (httpx.HTTPError, ValueError, GoogleAuthError, OSError):
        log.warning("Subscriber service unavailable")
        raise HTTPException(503, "Subscriber sign-in is temporarily unavailable.") from None


def install_subscriber_proxy(app: FastAPI):
    """Market-intelligence tools for signed-in subscribers. These pass the subscriber's own Google
    sign-in through (Authorization header) instead of the access code, and fail closed with a 503
    when SUBSCRIBER_API_URL isn't set."""
    tag = ["Subscribers"]

    @app.get("/subscriber/config", tags=tag, summary="Sign-in settings for the subscriber tools")
    async def subscriber_config(request: Request):
        """The public Google OAuth client ID the page needs to show the subscriber sign-in button."""
        return await subscriber_proxy("/api/v1/config", request)

    @app.get("/subscriber/me", tags=tag, summary="The signed-in subscriber")
    async def subscriber_me(request: Request):
        """Who the Google sign-in belongs to and whether they are a subscriber yet."""
        return await subscriber_proxy("/api/v1/subscribers/me", request)

    @app.post("/subscriber/signup", tags=tag, summary="Sign up as a subscriber")
    async def subscriber_signup(request: Request):
        """Registers the signed-in Google account, which must be on the staff's invitation list, and records the
        paper-only acknowledgement."""
        return await subscriber_proxy("/api/v1/subscribers/signup", request)

    @app.get("/subscriber/gameday/games", tags=tag, summary="Upcoming games with market data")
    async def subscriber_games(request: Request):
        """Scheduled and recently started games from the market-intelligence odds history (`limit` passes through)."""
        return await subscriber_proxy("/api/v1/subscribers/gameday/games", request)

    @app.get("/subscriber/gameday/games/{game_id}", tags=tag, summary="One game's market detail")
    async def subscriber_game(game_id: str, request: Request):
        """One game's score and quote analysis across bookmakers (`budget` passes through)."""
        return await subscriber_proxy(f"/api/v1/subscribers/gameday/games/{quote(game_id, safe='')}", request)

    @app.get("/subscriber/gameday/games/{game_id}/odds-history", tags=tag, summary="How one game's lines moved")
    async def subscriber_odds_history(game_id: str, request: Request):
        """The game's quotes over time, paged (`limit`, `offset` and `as_of` pass through)."""
        return await subscriber_proxy(
            f"/api/v1/subscribers/gameday/games/{quote(game_id, safe='')}/odds-history", request,
        )

    @app.post("/subscriber/gameplan/preview", tags=tag, summary="Preview a paper game plan")
    async def subscriber_preview(request: Request):
        """Filters the week's contests and prices the selected bets at the observed odds, without saving."""
        return await subscriber_proxy("/api/v1/subscribers/gameplan/preview", request)

    @app.get("/subscriber/gameplan/plans", tags=tag, summary="Your saved game plans")
    async def subscriber_plans(request: Request):
        """The subscriber's saved plans, newest first (`limit` and `offset` pass through)."""
        return await subscriber_proxy("/api/v1/subscribers/gameplan/plans", request)

    @app.post("/subscriber/gameplan/plans", tags=tag, summary="Save a game plan")
    async def subscriber_save_plan(request: Request):
        """Freezes a previewed plan so it can be compared with the final results later."""
        return await subscriber_proxy("/api/v1/subscribers/gameplan/plans", request)

    @app.get("/subscriber/gameplan/plans/{plan_id}", tags=tag, summary="One saved game plan")
    async def subscriber_plan(plan_id: UUID, request: Request):
        """A saved plan exactly as it was frozen."""
        return await subscriber_proxy(f"/api/v1/subscribers/gameplan/plans/{plan_id}", request)

    @app.get("/subscriber/gameplan/plans/{plan_id}/results", tags=tag, summary="How a saved game plan did")
    async def subscriber_results(plan_id: UUID, request: Request):
        """The current actual results for a saved plan's contests."""
        return await subscriber_proxy(f"/api/v1/subscribers/gameplan/plans/{plan_id}/results", request)
