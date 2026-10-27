"""HTTP clients for the other microservices.
  ETL    POST /ingest  {"teams": [..], "season": 2026} -> {"documents": [{"id","text","metadata"}]}
  ETL    GET  /odds?home=..&away=..&season=..  -> {"provider","as_of","home_spread","home_moneyline","away_moneyline"}
  REG    POST /predict {"home_team","away_team","season"} -> {"home_score": float, "away_score": float}
  ETL    POST /refresh {"season"} -> {"rows", "data_version"}
  ETL    GET  /slate?season=..&week=..  -> {"season","week","games": [{"game_id","home_team","away_team","odds",..}]}
  REG    POST /predict_batch {"season","games": [{"home_team","away_team"}]} -> {"predictions": [..], "skipped": [..]}
"""
import httpx
from . import config

TIMEOUT = httpx.Timeout(120.0)
SLATE_TIMEOUT = httpx.Timeout(600.0)   # a full CFBD re-scrape can take minutes


async def etl_ingest(teams: list[str], season: int) -> list[dict]:
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r = await c.post(f"{config.ETL_URL}/ingest", json={"teams": teams, "season": season})
        r.raise_for_status()
        return r.json()["documents"]


async def etl_odds(home: str, away: str, season: int) -> dict:
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r = await c.get(f"{config.ETL_URL}/odds", params={"home": home, "away": away, "season": season})
        r.raise_for_status()
        return r.json()


async def regression_predict(home: str, away: str, season: int) -> dict:
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r = await c.post(
            f"{config.REGRESSION_URL}/predict",
            json={"home_team": home, "away_team": away, "season": season, "include_plot": True},
        )
        r.raise_for_status()
        return r.json()

async def etl_refresh(season: int) -> dict:
    async with httpx.AsyncClient(timeout=SLATE_TIMEOUT) as c:
        r = await c.post(f"{config.ETL_URL}/refresh", json={"season": season})
        r.raise_for_status()
        return r.json()


async def etl_slate(season: int, week: int | None) -> dict:
    params = {"season": season} if week is None else {"season": season, "week": week}
    async with httpx.AsyncClient(timeout=TIMEOUT) as c:
        r = await c.get(f"{config.ETL_URL}/slate", params=params)
        r.raise_for_status()
        return r.json()


async def regression_predict_batch(games: list[dict], season: int) -> dict:
    async with httpx.AsyncClient(timeout=SLATE_TIMEOUT) as c:
        r = await c.post(f"{config.REGRESSION_URL}/predict_batch", json={"season": season, "games": games})
        r.raise_for_status()
        return r.json()