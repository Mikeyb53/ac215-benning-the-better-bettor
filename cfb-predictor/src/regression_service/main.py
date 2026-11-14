"""HTTP wrapper around the regression code.  Actual regression code is in predictor.py"""
import base64
import io
import logging
import os
import threading
import time

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

import cloud_logging
from predictor import NotEnoughGames, build_matchup_distributions, predict_matchup

cloud_logging.setup()
class _HideHealth(logging.Filter):
    def filter(self, record):
        return "/health" not in record.getMessage()

logging.getLogger("uvicorn.access").addFilter(_HideHealth())
log = logging.getLogger("regression")
app = FastAPI(title="Better Bettor Regression Service", version="3.0.0", description=(
    "Predicts both teams' scores with the promoted gradient-boosting model, by Monte Carlo sampling "
    "each team's game stats, and returns medians, 50% ranges and an optional distribution plot. "
    "Private service: on Cloud Run only the orchestrator's service account may call it. To browse these docs there, run `gcloud run services proxy bettor-regression --region=us-central1 --port=8002` and open http://localhost:8002/docs. With docker compose, open http://localhost:8002/docs."))

DATA_PATH = os.getenv("DATA_PATH", "/app/data/complete_df.csv")
_lock = threading.Lock()                 # matplotlib's pyplot isn't thread-safe
_cache = {"mtime": None, "df": None}


class PredictRequest(BaseModel):
    home_team: str = Field(description="Home team, CFBD spelling", examples=["Ohio State"])
    away_team: str = Field(description="Away team, CFBD spelling", examples=["Michigan"])
    season: int = Field(2026, description="Season whose stats are sampled")
    include_plot: bool = Field(True, description="Also return the score distributions as a base64 PNG")


class Matchup(BaseModel):
    home_team: str = Field(description="Home team, CFBD spelling")
    away_team: str = Field(description="Away team, CFBD spelling")


class BatchRequest(BaseModel):
    season: int = Field(2026, description="Season whose stats are sampled")
    games: list[Matchup] = Field(description="The matchups to predict")


def _load_df() -> pd.DataFrame:
    """Reload the CSV only when the ETL has rewritten it."""
    if not os.path.exists(DATA_PATH):
        raise HTTPException(
            503, f"No season data at {DATA_PATH} yet. Run the ETL first "
                 "(call the orchestrator's /predict with refresh=true).")
    mtime = os.path.getmtime(DATA_PATH)
    if _cache["mtime"] != mtime:
        _cache["df"] = pd.read_csv(DATA_PATH)
        _cache["mtime"] = mtime
        log.info("loaded %d rows from %s", len(_cache["df"]), DATA_PATH)
    return _cache["df"]


@app.get("/health", summary="Liveness check")
def health():
    return {"status": "ok"}

# Helpers:
def _check_season(df: pd.DataFrame, season: int):
    if not (df["Season"] == season).any():
        raise HTTPException(400, f"Season {season} not in data (have {sorted(df['Season'].unique().tolist())})")


def _summary(home: str, away: str, preds_h, preds_a) -> dict:
    q = lambda a, p: float(np.quantile(a, p))
    return {
        "home_team": home,
        "away_team": away,
        "home_score": float(np.median(preds_h)),
        "away_score": float(np.median(preds_a)),
        "home_range_50": [q(preds_h, 0.25), q(preds_h, 0.75)],
        "away_range_50": [q(preds_a, 0.25), q(preds_a, 0.75)],
    }


@app.post("/predict", summary="Predict one game, with a plot")
def predict(req: PredictRequest):
    """Median scores and 50% ranges for both teams. 404 for an unknown team (or one without enough
    FBS games yet to simulate), 400 for a season
    not in the data, 503 before the ETL has written any data."""
    df = _load_df()
    _check_season(df, req.season)
    # if not (df["Season"] == req.season).any():
    #     raise HTTPException(400, f"Season {req.season} not in data (have {sorted(df['Season'].unique().tolist())})")
    known = set(df["Team"].unique())
    missing = [t for t in (req.home_team, req.away_team) if t not in known]
    if missing:
        raise HTTPException(404, f"Teams not found: {missing}. Names must match CFBD, e.g. 'Ohio State'.")

    # Lock mitigates the risk of producing multiple plots with matplotlib (a known issue)
    with _lock:
        try:
            preds_h, preds_a, fig = build_matchup_distributions(df, req.home_team, req.away_team)
        except NotEnoughGames as e:
            raise HTTPException(404, str(e))
        plot_b64 = None
        if req.include_plot:
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=150)
            plot_b64 = base64.b64encode(buf.getvalue()).decode()
        plt.close(fig)
    return {**_summary(req.home_team, req.away_team, preds_h, preds_a), "plot_png_base64": plot_b64}

    # q = lambda a, p: float(np.quantile(a, p))
    # return {
    #     "home_team": req.home_team,
    #     "away_team": req.away_team,
    #     "home_score": float(np.median(preds_h)),
    #     "away_score": float(np.median(preds_a)),
    #     "home_range_50": [q(preds_h, 0.25), q(preds_h, 0.75)],
    #     "away_range_50": [q(preds_a, 0.25), q(preds_a, 0.75)],
    #     "plot_png_base64": plot_b64,
    # }

@app.post("/predict_batch", summary="Predict many games at once")
def predict_batch(req: BatchRequest):
    """Predict many matchups at once (no plots). A game whose team has no stats yet
    is listed under "skipped" instead of failing the whole batch."""
    started = time.monotonic()
    df = _load_df()
    _check_season(df, req.season)
    known = set(df["Team"].unique())
    predictions, skipped = [], []
    for g in req.games:
        missing = [t for t in (g.home_team, g.away_team) if t not in known]
        if missing:
            skipped.append({"home_team": g.home_team, "away_team": g.away_team,
                            "reason": f"No stats for {missing}"})
            continue
        try:
            preds_h, preds_a = predict_matchup(df, g.home_team, g.away_team)
        except NotEnoughGames as e:
            skipped.append({"home_team": g.home_team, "away_team": g.away_team, "reason": str(e)})
            continue
        predictions.append(_summary(g.home_team, g.away_team, preds_h, preds_a))
    seconds = round(time.monotonic() - started, 1)
    cloud_logging.event(log, "batch_predicted", f"predicted {len(predictions)} games in {seconds}s, skipped {len(skipped)}",
                        season=req.season, games=len(predictions), skipped=len(skipped), seconds=seconds)
    return {"predictions": predictions, "skipped": skipped}
