"""Server-side contest matching and subscriber-service access for coach comparisons."""

import asyncio
import datetime as dt
import logging
import re
from urllib.parse import quote

import httpx
from fastapi import HTTPException, Request
from google.auth.exceptions import GoogleAuthError

from . import clients, config

log = logging.getLogger(__name__)


async def subscriber_json(request: Request, base_url: str, method: str, path: str, **kwargs):
    if not base_url:
        raise HTTPException(503, "A subscriber analysis service is not configured.")
    headers = {"Authorization": request.headers["authorization"]}
    try:
        if config.SUBSCRIBER_SERVICE_AUTH:
            token = await asyncio.to_thread(clients._id_token, base_url)
            headers["X-Serverless-Authorization"] = f"Bearer {token}"
        async with httpx.AsyncClient(timeout=clients.TIMEOUT) as client:
            response = await client.request(method, f"{base_url}{path}", headers=headers, **kwargs)
        if response.status_code in (401, 403, 404, 429):
            payload = response.json()
            raise HTTPException(response.status_code, payload.get("detail", "Subscriber request failed."),
                                headers={"Retry-After": response.headers["retry-after"]}
                                if "retry-after" in response.headers else None)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Invalid service response")
        return data
    except (httpx.HTTPError, ValueError, GoogleAuthError, OSError):
        log.warning("Subscriber analysis upstream unavailable", exc_info=True)
        raise HTTPException(503, "A subscriber analysis service is temporarily unavailable.") from None


def parse_time(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("A timezone-aware timestamp is required")
    return parsed.astimezone(dt.timezone.utc)


def normalize(name: str) -> str:
    value = " ".join(name.strip().lower().split())
    return re.sub(r"^app state(?=$|\s)", "appalachian state", value)


def match_game(game: dict, candidates: list[dict], games: list[dict]) -> dict | None:
    def choices(contest):
        day = parse_time(contest.get("display_commence_time") or contest["commence_time"]).date()
        home, away = normalize(contest["home_team"]), normalize(contest["away_team"])
        found = []
        for index, prediction in enumerate(candidates):
            if not prediction.get("start_date"):
                continue
            other_day = parse_time(prediction["start_date"]).date()
            ph, pa = normalize(prediction["home_team"]), normalize(prediction["away_team"])
            if not home or not away or not ph or not pa or abs((day - other_day).days) > 1:
                continue
            direct = ph in home and pa in away
            reverse = pa in home and ph in away
            if direct != reverse:
                found.append((index, reverse))
        return found

    all_choices = [choices(item) for item in games]
    direct = {index for group in all_choices for index, reverse in group if not reverse}
    preferred = [[(index, reverse) for index, reverse in group if not reverse or index not in direct]
                 for group in all_choices]
    selected = next((group for contest, group in zip(games, preferred)
                     if contest["game_id"] == game["game_id"]), [])
    if len(selected) != 1:
        return None
    index, _ = selected[0]
    if sum(index == candidate for group in preferred for candidate, _ in group) != 1:
        return None
    return candidates[index]


def detail_path(game_id: str) -> str:
    return f"/api/v1/subscribers/gameday/games/{quote(game_id, safe='')}"
