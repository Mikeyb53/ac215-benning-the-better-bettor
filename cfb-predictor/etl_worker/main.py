"""HTTP wrapper around the ETL code. Scraping code lives in etl.py."""

import logging
import threading

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import etl                              # your existing scraping code
from documents import build_documents
from odds import fetch_odds

logging.basicConfig(level=logging.INFO)
class _HideHealth(logging.Filter):
    def filter(self, record):
        return "/health" not in record.getMessage()

logging.getLogger("uvicorn.access").addFilter(_HideHealth())
log = logging.getLogger("etl_worker")
app = FastAPI(title="ETL Worker")
_scrape_lock = threading.Lock()         # one scrape/CSV write at a time


class IngestRequest(BaseModel):
    teams: list[str]
    season: int = 2026


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ingest")
def ingest(req: IngestRequest):
    """Re-scrape CFBD (refreshing complete_df.csv for the regression service)
    and return text documents for the requested teams."""
    with _scrape_lock:
        try:
            df = etl.scrape_me_some_data(req.season)
        except Exception as e:
            log.exception("scrape failed")
            raise HTTPException(502, f"CFBD scrape failed: {e}")
    if df is None or df.empty:
        raise HTTPException(502, "CFBD returned no data")

    docs, unknown = build_documents(df, req.teams, req.season)
    if unknown:
        raise HTTPException(404, {
            "unknown_teams": unknown,   # maps each bad name to close matches
            "hint": "Use CFBD team names, e.g. 'Ohio State'",
        })
    return {"documents": docs, "rows": len(df)}


@app.get("/odds")
def odds(home: str, away: str, season: int = 2026):
    try:
        result = fetch_odds(home, away, season)
    except Exception as e:
        log.exception("odds failed")
        raise HTTPException(502, f"CFBD lines request failed: {e}")
    if result is None:
        raise HTTPException(404, f"No betting lines found for {away} at {home} in {season}")
    return result
