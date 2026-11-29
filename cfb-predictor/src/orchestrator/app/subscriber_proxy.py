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
    @app.get("/subscriber/config", tags=["Service"])
    async def subscriber_config(request: Request):
        return await subscriber_proxy("/api/v1/config", request)

    @app.get("/subscriber/me", tags=["Service"])
    async def subscriber_me(request: Request):
        return await subscriber_proxy("/api/v1/subscribers/me", request)

    @app.post("/subscriber/signup", tags=["Service"])
    async def subscriber_signup(request: Request):
        return await subscriber_proxy("/api/v1/subscribers/signup", request)

    @app.get("/subscriber/gameday/games", tags=["Service"])
    async def subscriber_games(request: Request):
        return await subscriber_proxy("/api/v1/subscribers/gameday/games", request)

    @app.get("/subscriber/gameday/games/{game_id}", tags=["Service"])
    async def subscriber_game(game_id: str, request: Request):
        return await subscriber_proxy(f"/api/v1/subscribers/gameday/games/{quote(game_id, safe='')}", request)

    @app.get("/subscriber/gameday/games/{game_id}/odds-history", tags=["Service"])
    async def subscriber_odds_history(game_id: str, request: Request):
        return await subscriber_proxy(
            f"/api/v1/subscribers/gameday/games/{quote(game_id, safe='')}/odds-history", request,
        )

    @app.post("/subscriber/gameplan/preview", tags=["Service"])
    async def subscriber_preview(request: Request):
        return await subscriber_proxy("/api/v1/subscribers/gameplan/preview", request)

    @app.api_route("/subscriber/gameplan/plans", methods=["GET", "POST"], tags=["Service"])
    async def subscriber_plans(request: Request):
        return await subscriber_proxy("/api/v1/subscribers/gameplan/plans", request)

    @app.get("/subscriber/gameplan/plans/{plan_id}", tags=["Service"])
    async def subscriber_plan(plan_id: UUID, request: Request):
        return await subscriber_proxy(f"/api/v1/subscribers/gameplan/plans/{plan_id}", request)

    @app.get("/subscriber/gameplan/plans/{plan_id}/results", tags=["Service"])
    async def subscriber_results(plan_id: UUID, request: Request):
        return await subscriber_proxy(f"/api/v1/subscribers/gameplan/plans/{plan_id}/results", request)
