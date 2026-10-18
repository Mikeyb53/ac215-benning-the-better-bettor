"""HTTP clients for the other microservices.
  ETL    POST /ingest  {"teams": [..], "season": 2026} -> {"documents": [{"id","text","metadata"}]}
  ETL    GET  /odds?home=..&away=..&season=..  -> {"provider","as_of","home_spread","home_moneyline","away_moneyline"}
  REG    POST /predict {"home_team","away_team","season"} -> {"home_score": float, "away_score": float}
"""
import httpx
from . import config

TIMEOUT = httpx.Timeout(120.0)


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
