"""HTTP wrapper around the ETL code. Scraping code lives in etl.py."""

import logging
import threading
import datetime
import hashlib
import json
import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

import cloud_logging
import etl                              # your existing scraping code
from documents import build_documents
from odds import POSTSEASON_BASE, all_kicked_off, current_week, fetch_odds, fetch_slate, team_colors, week_windows


MANIFEST_PATH = os.getenv("DATA_MANIFEST_PATH", "/app/data/data_manifest.jsonl")
LATEST_PATH = os.path.join(os.path.dirname(MANIFEST_PATH), "data_version.json")

def make_data_version(df, season: int) -> dict:
    """Fingerprint of the scraped dataset: identical data gives an identical id."""
    digest = hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()
    return {
        "id": f"cfbd-{season}-{digest[:8]}",
        "season": season,
        "rows": len(df),
        "columns": len(df.columns),
        "sha256": digest,
        "scraped_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }

cloud_logging.setup()
class _HideHealth(logging.Filter):
    def filter(self, record):
        return "/health" not in record.getMessage()

logging.getLogger("uvicorn.access").addFilter(_HideHealth())
log = logging.getLogger("etl_worker")
app = FastAPI(title="Better Bettor ETL Worker", version="3.0.0", description=(
    "Scrapes College Football Data (CFBD) stats into `complete_df.csv` for the regression service, "
    "builds the text chunks the orchestrator embeds, and looks up games and betting lines. "
    "Private service: on Cloud Run only the orchestrator's service account may call it. To browse these docs there, run `gcloud run services proxy bettor-etl --region=us-central1 --port=8001` and open http://localhost:8001/docs. With docker compose, open http://localhost:8001/docs."))
_scrape_lock = threading.Lock()         # one scrape/CSV write at a time


class IngestRequest(BaseModel):
    teams: list[str] = Field(description="Teams to build documents for, CFBD spelling", examples=[["Ohio State", "Michigan"]])
    season: int = Field(2026, description="Season to scrape")


@app.get("/health", summary="Liveness check")
def health():
    return {"status": "ok"}


def _scrape(season: int):
    """Re-scrape CFBD, rewriting complete_df.csv for the regression service."""
    with _scrape_lock:
        try:
            df = etl.scrape_me_some_data(season)
        except Exception as e:
            cloud_logging.event(log, "scrape_failed", f"scrape of {season} failed", logging.ERROR,
                                exc_info=True, season=season)
            raise HTTPException(502, f"CFBD scrape failed: {e}")
    if df is None or df.empty:
        raise HTTPException(502, "CFBD returned no data")
    return df


def _record_version(df, season: int) -> dict:
    version = make_data_version(df, season)
    cloud_logging.event(log, "scrape_completed", f"data version {version['id']} ({len(df)} rows)",
                        season=season, rows=len(df), data_version=version["id"])
    try:
        with open(MANIFEST_PATH, "a") as f:          # full history of scrapes
            f.write(json.dumps(version) + "\n")
        def write_latest(tmp):                       # the version currently in complete_df.csv
            with open(tmp, "w") as f:
                json.dump(version, f)
        etl.write_atomic(LATEST_PATH, write_latest)
    except OSError:
        log.warning("could not write data manifest")
    return version


@app.post("/ingest", summary="Re-scrape CFBD and return documents for some teams")
def ingest(req: IngestRequest):
    """Re-scrape CFBD (refreshing complete_df.csv for the regression service)
    and return text documents for the requested teams."""
    df = _scrape(req.season)
    # Record the version before any 404: the scrape has already rewritten complete_df.csv
    version = _record_version(df, req.season)
    docs, unknown = build_documents(df, req.teams, req.season)
    if unknown:
        raise HTTPException(404, {
            "unknown_teams": unknown,   # maps each bad name to close matches
            "hint": "Use CFBD team names, e.g. 'Ohio State'",
        })
    for d in docs:
        d.setdefault("metadata", {})["data_version"] = version["id"]
    return {"documents": docs, "rows": len(df), "data_version": version}


class RefreshRequest(BaseModel):
    season: int = Field(2026, description="Season to scrape")
    documents: bool = Field(False, description="Also return the text documents for every team in the season, "
                                               "for the orchestrator's vector store")


@app.post("/refresh", summary="Re-scrape CFBD for every team")
def refresh(req: RefreshRequest):
    """Re-scrape CFBD for every team (used by the weekly slate). With `documents`, also return each
    team's text documents from the same scrape, so the vector store is refreshed without a second one."""
    df = _scrape(req.season)
    version = _record_version(df, req.season)
    result = {"rows": len(df), "data_version": version}
    if req.documents:
        teams = sorted(df.loc[df["Season"] == req.season, "Team"].dropna().unique())
        docs, _ = build_documents(df, teams, req.season)
        for d in docs:
            d.setdefault("metadata", {})["data_version"] = version["id"]
        result["documents"] = docs
    return result


@app.get("/odds", summary="Betting lines for one game")
def odds(home: str, away: str, season: int = 2026):
    """The consensus spread, total and moneylines for `away` at `home` (CFBD spelling)."""
    try:
        result = fetch_odds(home, away, season)
    except Exception as e:
        log.exception("odds failed")
        raise HTTPException(502, f"CFBD lines request failed: {e}")
    if result is None:
        raise HTTPException(404, f"No betting lines found for {away} at {home} in {season}")
    return result

@app.get("/team-colors", summary="FBS team helmet colors")
def colors(season: int = 2026):
    try:
        return {"season": season, "teams": team_colors(season, strict=True)}
    except Exception as e:
        log.exception("team color catalog failed")
        raise HTTPException(502, "Team color catalog unavailable") from e

@app.get("/week-windows", summary="Calendar windows for GameIntel weeks")
def calendar_windows(season: int = 2026):
    try:
        return {"season": season, "windows": week_windows(season)}
    except Exception as e:
        cloud_logging.event(log, "week_windows_failed", f"calendar for {season} failed", logging.ERROR,
                            exc_info=True, season=season)
        raise HTTPException(502, f"CFBD calendar request failed: {e}") from e


@app.get("/slate", summary="A week's games, lines and final scores")
def slate(season: int = 2026, week: int | None = None):
    """FBS-vs-FBS games and lines for one week; defaults to the upcoming week. Once every game of
    the current week has kicked off (the weekend before CFBD's week window closes), the default
    moves on to the next week, if it has games; after the last regular week, that's the first
    postseason week. Bowl and playoff games are weeks above 20: 21 is the postseason's first
    seven days, 22 the next seven, and so on."""
    try:
        if week is None:
            week = current_week(season)
            if week is None:
                raise HTTPException(404, f"No remaining weeks in {season}")
            games = fetch_slate(season, week)
            if all_kicked_off(games):
                following = week + 1
                upcoming = fetch_slate(season, following)
                if not upcoming and week < POSTSEASON_BASE:
                    following = POSTSEASON_BASE + 1
                    upcoming = fetch_slate(season, following)
                if upcoming:
                    week, games = following, upcoming
        else:
            games = fetch_slate(season, week)
    except HTTPException:
        raise
    except Exception as e:
        cloud_logging.event(log, "slate_failed", f"slate for {season} week {week} failed", logging.ERROR,
                            exc_info=True, season=season, week=week)
        raise HTTPException(502, f"CFBD games/lines request failed: {e}")
    return {"season": season, "week": week, "games": games}
