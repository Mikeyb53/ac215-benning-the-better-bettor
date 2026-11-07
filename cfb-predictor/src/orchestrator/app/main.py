import logging
from pathlib import Path
from anthropic import AsyncAnthropic
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
# from pydantic import BaseModel
import httpx
import asyncio
import secrets
import time

import datetime as dt
import json

# from . import clients, config, vectorstore
# from .betting import analyze, guidance_topics
from .betting_guidance import ingest_guidance
from .prompt import SYSTEM, build_prompt
from .betting import analyze, guidance_topics, rank_opportunities
from pydantic import BaseModel, Field
# from . import clients, config, portfolio, vectorstore

from . import clients, cloud_logging, config, portfolio, storage, tracking, vectorstore

cloud_logging.setup()
log = logging.getLogger("orchestrator")
app = FastAPI(title="CFB Predictor Orchestrator")
llm = AsyncAnthropic()  # reads ANTHROPIC_API_KEY from env


def require_code(x_access_code: str = Header(default="")):
    """Guards the endpoints that spend money or write data. Staff get the code with the URL."""
    if config.ACCESS_CODE and not secrets.compare_digest(x_access_code.encode(), config.ACCESS_CODE.encode()):
        raise HTTPException(401, "That access code is not right. Enter the code at the top of the page.")



def _upstream_error(e: httpx.HTTPError) -> HTTPException:
    """Log a failed call to another service (an alert counts these) and turn it into a 502."""
    try:
        url = str(e.request.url)
    except RuntimeError:      # httpx raises when the error has no request attached
        url = None
    cloud_logging.event(log, "upstream_error", f"upstream service error: {e}", logging.WARNING, url=url)
    return HTTPException(502, f"Upstream service error: {e}")


@app.on_event("startup")
def load_vectors():
    """With no Qdrant server (Cloud Run), refill the in-memory collection from its snapshot."""
    if not config.QDRANT_URL:
        try:
            log.info("restored %d vector points", vectorstore.load_snapshot())
        except Exception:
            log.warning("could not restore the vector snapshot; starting empty", exc_info=True)


@app.get("/", include_in_schema=False)
def ui():
    return FileResponse(STATIC_DIR / "index.html")

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/status")
def status():
    """What the UI needs on load: whether to ask for a code, and whether picks are paper picks."""
    return {
        "access_code_required": bool(config.ACCESS_CODE),
        "paper_mode": config.PAPER_MODE,
        "backtest_season": config.CALIBRATION.get("season"),
        "settings": {"home_field_pts": config.HOME_FIELD_PTS, "margin_sd": config.MARGIN_SD,
                     "model_weight": config.MODEL_WEIGHT},
    }


STATIC_DIR = Path(__file__).parent / "static"

class PredictRequest(BaseModel):
    home_team: str
    away_team: str
    season: int = 2026
    refresh: bool = False   # re-run ETL before predicting


@app.post("/predict", dependencies=[Depends(require_code)])
async def predict(req: PredictRequest):
    h, a, s = req.home_team, req.away_team, req.season
    try:
        if req.refresh:
            docs = await clients.etl_ingest([h, a], s)
            n = await asyncio.to_thread(vectorstore.upsert_documents, docs)
            # n = vectorstore.upsert_documents(docs)
            ingest_guidance()
            log.info("ingested %d documents", n)

        pred = await clients.regression_predict(h, a, s)
        odds = await clients.etl_odds(h, a, s)
    except httpx.HTTPError as e:
        raise _upstream_error(e)

    analysis = analyze(h, a, pred, odds)
    topics = guidance_topics(analysis)
    guidance = vectorstore.get_guidance(topics)
    q = "offense defense scoring efficiency recent form strength of schedule"
    home_ctx = await asyncio.to_thread(vectorstore.search_team, h, s, q)
    # home_ctx = vectorstore.search_team(h, s, q)
    away_ctx = vectorstore.search_team(a, s, q)

    started = time.monotonic()
    msg = await llm.messages.create(
        model=config.ANTHROPIC_MODEL,
        max_tokens=4000,
        system=SYSTEM,
        messages=[{"role": "user", "content": build_prompt(h, a, s, pred, odds, analysis, home_ctx, away_ctx, guidance)}],
    )
    narrative = "".join(b.text for b in msg.content if b.type == "text")
    usage = getattr(msg, "usage", None)
    cloud_logging.event(log, "llm_call", f"LLM analysis for {a} at {h}", model=config.ANTHROPIC_MODEL,
                        seconds=round(time.monotonic() - started, 1),
                        input_tokens=getattr(usage, "input_tokens", None),
                        output_tokens=getattr(usage, "output_tokens", None))
    return {
        "predicted_score": {h: pred["home_score"], a: pred["away_score"]},
        "odds": odds,
        "betting_analysis": analysis,
        "narrative": narrative,
        "coach_topics": topics, 
        "plot_png_base64": pred.get("plot_png_base64"),
    }

class WeekRequest(BaseModel):
    season: int = 2026
    week: int | None = None   # None = the upcoming week
    refresh: bool = False     # re-scrape CFBD stats before predicting


@app.post("/week", dependencies=[Depends(require_code)])
async def predict_week(req: WeekRequest):
    """Predict every FBS-vs-FBS game in a week and run the betting math on each."""
    try:
        if req.refresh:
            await clients.etl_refresh(req.season)
        slate = await clients.etl_slate(req.season, req.week)
        batch = await clients.regression_predict_batch(
            [{"home_team": g["home_team"], "away_team": g["away_team"]} for g in slate["games"]],
            req.season,
        )
    except httpx.HTTPError as e:
        raise _upstream_error(e)

    preds = {(p["home_team"], p["away_team"]): p for p in batch["predictions"]}
    games = []
    for g in slate["games"]:
        h, a = g["home_team"], g["away_team"]
        pred = preds.get((h, a))
        if pred is None:          # regression skipped it (no stats for a team)
            continue
        games.append({
            **g,
            "predicted_score": {h: pred["home_score"], a: pred["away_score"]},
            "predicted_range_50": {h: pred["home_range_50"], a: pred["away_range_50"]},
            # "betting_analysis": analyze(h, a, pred, g["odds"]) if g["odds"] else None,
            "betting_analysis": analyze(h, a, pred, g["odds"], g.get("neutral_site", False)) if g["odds"] else None,
        })
    opportunities = rank_opportunities(games)
    cloud_logging.event(log, "week_predicted", f"week {slate['week']}: predicted {len(games)} games, skipped {len(batch['skipped'])}",
                        season=slate["season"], week=slate["week"], games=len(games),
                        skipped=len(batch["skipped"]), opportunities=len(opportunities))
    return {
        "season": slate["season"],
        "week": slate["week"],
        "opportunities": opportunities,
        "games": games,
        "skipped": batch["skipped"],
    }


class AllocateRequest(BaseModel):
    bankroll: float = Field(gt=0)
    opportunities: list[dict]                            # the "opportunities" list from /week
    kelly_multiplier: float = Field(0.25, gt=0, le=1)    # 0.25 = quarter Kelly
    max_bet_pct: float = Field(0.03, gt=0, le=1)         # cap on any single bet
    max_total_pct: float = Field(0.15, gt=0, le=1)       # cap on the whole week
    include_caution: bool = False                        # stake caution-flagged games too


@app.post("/allocate")
def allocate(req: AllocateRequest):
    """Suggest how to spread a bankroll across the week's opportunities."""
    return portfolio.allocate(req.opportunities, req.bankroll, req.kelly_multiplier,
                              req.max_bet_pct, req.max_total_pct, req.include_caution)


def _data_version() -> dict | None:
    """The ETL's fingerprint of the stats file currently feeding the model, if any."""
    try:
        with open(Path(config.DATA_DIR) / "data_version.json") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class LockRequest(BaseModel):
    week: dict          # the /week response the plan was built from
    allocation: dict    # the /allocate response being locked


@app.post("/lock", dependencies=[Depends(require_code)])
def lock_plan(req: LockRequest):
    """Save the week's predictions, lines and stakes before kickoff. A week can be locked once."""
    plan = tracking.build_plan(req.week, req.allocation, dt.datetime.now(dt.timezone.utc), _data_version())
    path = f"{tracking.week_dir(plan['season'], plan['week'])}/plan.json"
    try:
        storage.write_json(path, plan)
    except FileExistsError:
        raise HTTPException(409, f"Week {plan['week']} is already locked; a locked plan can't be changed.")
    except Exception as e:
        log.exception("saving plan failed")
        raise HTTPException(502, f"Could not save the plan: {e}")

    if plan["data_version"]:     # keep the stats behind the plan, once per data version
        try:
            storage.write_file(f"stats/{plan['data_version']['id']}.csv",
                               str(Path(config.DATA_DIR) / "complete_df.csv"), "text/csv")
        except FileExistsError:
            pass
        except Exception:
            log.warning("could not save the stats snapshot", exc_info=True)
    cloud_logging.event(log, "plan_locked", f"locked week {plan['week']}: {len(plan['bets'])} bets",
                        season=plan["season"], week=plan["week"], bets=len(plan["bets"]),
                        total_staked=plan["total_staked"])
    return {"path": path, "bets": len(plan["bets"]), "total_staked": plan["total_staked"],
            "excluded_started": plan["excluded_started"]}


class GradeRequest(BaseModel):
    season: int = 2026


@app.post("/grade", dependencies=[Depends(require_code)])
async def grade_weeks(req: GradeRequest):
    """Score every locked week that isn't fully graded yet, then return the season record."""
    now = dt.datetime.now(dt.timezone.utc)
    try:
        for week in tracking.locked_weeks(storage.list_paths(f"weeks/{req.season}/")):
            folder = tracking.week_dir(req.season, week)
            old = storage.read_json(f"{folder}/results.json")
            if old and old["complete"]:
                continue
            final = await clients.etl_slate(req.season, week)
            results = tracking.grade(storage.read_json(f"{folder}/plan.json"), final["games"], now)
            storage.write_json(f"{folder}/results.json", results, overwrite=True)
            cloud_logging.event(log, "week_graded", f"graded week {week}", season=req.season, week=week,
                                complete=results["complete"])
    except httpx.HTTPError as e:
        raise _upstream_error(e)
    return performance(req.season)


@app.get("/performance")
def performance(season: int = 2026):
    """The season's record from the stored plans and results (reads only)."""
    try:
        paths = storage.list_paths(f"weeks/{season}/")
        plans, results = {}, {}
        for week in tracking.locked_weeks(paths):
            folder = tracking.week_dir(season, week)
            plans[week] = storage.read_json(f"{folder}/plan.json")
            if f"{folder}/results.json" in paths:
                results[week] = storage.read_json(f"{folder}/results.json")
    except Exception as e:
        log.exception("reading plans failed")
        raise HTTPException(502, f"Could not read saved plans: {e}")
    return tracking.season_summary(season, plans, results)
