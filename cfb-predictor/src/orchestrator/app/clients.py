"""HTTP clients for the other microservices.
  ETL    POST /ingest  {"teams": [..], "season": 2026} -> {"documents": [{"id","text","metadata"}]}
  ETL    GET  /odds?home=..&away=..&season=..  -> {"provider","as_of","home_spread","home_moneyline","away_moneyline"}
  REG    POST /predict {"home_team","away_team","season"} -> {"home_score": float, "away_score": float}
  ETL    POST /refresh {"season", "documents"} -> {"rows", "data_version", "documents" (when asked)}
  ETL    GET  /slate?season=..&week=..  -> {"season","week","games": [{"game_id","home_team","away_team","odds",..}]}
  REG    POST /predict_batch {"season","games": [{"home_team","away_team"}]} -> {"predictions": [..], "skipped": [..]}
"""
import asyncio
import time

import httpx
from . import config

TIMEOUT = httpx.Timeout(120.0)
# For calls that wait on CFBD: a full re-scrape (/ingest, /refresh) or several lookups (/slate) can
# take minutes, since the ETL gives each CFBD call up to 3 x 60 s plus backoff (etl_worker/cfbd.py)
SLATE_TIMEOUT = httpx.Timeout(600.0)
_tokens: dict[str, tuple[str, float]] = {}   # audience -> (ID token, when to replace it)


def _id_token(audience: str) -> str:
    """A token proving who this service is, from the Cloud Run metadata server. Tokens last
    an hour, so reuse one for 50 minutes."""
    token, expires = _tokens.get(audience, ("", 0.0))
    if time.time() >= expires:
        import google.auth.transport.requests
        import google.oauth2.id_token
        token = google.oauth2.id_token.fetch_id_token(google.auth.transport.requests.Request(), audience)
        _tokens[audience] = (token, time.time() + 3000)
    return token


async def _client(url: str, timeout: httpx.Timeout) -> httpx.AsyncClient:
    """An HTTP client for another service, signed in when the services are private (Cloud Run)."""
    headers = {}
    if config.SERVICE_AUTH:
        headers["Authorization"] = f"Bearer {await asyncio.to_thread(_id_token, url)}"
    return httpx.AsyncClient(timeout=timeout, headers=headers)


async def etl_ingest(teams: list[str], season: int) -> list[dict]:
    async with await _client(config.ETL_URL, SLATE_TIMEOUT) as c:
        r = await c.post(f"{config.ETL_URL}/ingest", json={"teams": teams, "season": season})
        r.raise_for_status()
        return r.json()["documents"]


async def etl_odds(home: str, away: str, season: int) -> dict:
    async with await _client(config.ETL_URL, TIMEOUT) as c:
        r = await c.get(f"{config.ETL_URL}/odds", params={"home": home, "away": away, "season": season})
        r.raise_for_status()
        return r.json()


async def regression_predict(home: str, away: str, season: int) -> dict:
    async with await _client(config.REGRESSION_URL, TIMEOUT) as c:
        r = await c.post(
            f"{config.REGRESSION_URL}/predict",
            json={"home_team": home, "away_team": away, "season": season, "include_plot": False},
        )
        r.raise_for_status()
        return r.json()

async def etl_refresh(season: int, documents: bool = False) -> dict:
    async with await _client(config.ETL_URL, SLATE_TIMEOUT) as c:
        r = await c.post(f"{config.ETL_URL}/refresh", json={"season": season, "documents": documents})
        r.raise_for_status()
        return r.json()


async def etl_slate(season: int, week: int | None) -> dict:
    params = {"season": season} if week is None else {"season": season, "week": week}
    async with await _client(config.ETL_URL, SLATE_TIMEOUT) as c:
        r = await c.get(f"{config.ETL_URL}/slate", params=params)
        r.raise_for_status()
        return r.json()

async def etl_team_colors(season: int) -> dict:
    async with await _client(config.ETL_URL, SLATE_TIMEOUT) as c:
        r = await c.get(f"{config.ETL_URL}/team-colors", params={"season": season})
        r.raise_for_status()
        return r.json()


async def etl_week_windows(season: int) -> dict:
    async with await _client(config.ETL_URL, SLATE_TIMEOUT) as c:
        r = await c.get(f"{config.ETL_URL}/week-windows", params={"season": season})
        r.raise_for_status()
        return r.json()


async def regression_predict_batch(games: list[dict], season: int) -> dict:
    async with await _client(config.REGRESSION_URL, SLATE_TIMEOUT) as c:
        r = await c.post(f"{config.REGRESSION_URL}/predict_batch", json={"season": season, "games": games})
        r.raise_for_status()
        return r.json()
