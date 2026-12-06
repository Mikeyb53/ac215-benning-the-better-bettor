"""Replays a held-out season game by game, the way the app would have seen it, and
calibrates the betting settings from what actually happened.

For each game it predicts both teams' scores the way the regression service does (Monte
Carlo samples of each team's earlier games that season), then compares the prediction with
the line and the final score. From those games it estimates:

  home_field_pts  average gap between the actual and predicted margin at non-neutral sites
  margin_sd       standard deviation of the actual margin around the prediction
  model_weight    the model/market blend that best predicts winners (lowest log loss)

and replays the app's betting rules (one best bet per game, MIN_EV, ML_PRICE_LIMIT) under
both the app's current settings and the calibrated ones, grading every bet at $1.

  python backtest.py --team-games-uri ../../training/complete_df.csv --games-uri games_2025.csv \
                     --model-dir outputs --output-dir backtest --wandb-mode disabled
"""
import argparse
import io
import json
import math
import os
import tempfile
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
import wandb
from scipy.stats import norm

from train import load_wandb_key, read_bytes, read_data, save_outputs

# The app's settings today (src/orchestrator/app/config.py and betting.py). A test checks
# they still match, so the backtest always compares against what the app actually does.
CURRENT = {"home_field_pts": 3.0, "margin_sd": 15.0, "model_weight": 0.5}
SPREAD_PRICE = -110
MIN_EV = 0.02
ML_PRICE_LIMIT = 250
CAUTION_EDGE_PTS = 7.0
EV_BUCKETS = [(0.02, 0.05), (0.05, 0.10), (0.10, math.inf)]


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--team-games-uri", required=True, help="team-game stats CSV (the training data format)")
    p.add_argument("--games-uri", required=True, help="the season's games with final scores and lines (prepare.py)")
    p.add_argument("--model-dir", required=True, help="folder or gs:// prefix with model.joblib and feature_columns.json")
    p.add_argument("--output-dir", default="backtest", help="local folder or gs:// prefix for the results")
    p.add_argument("--season", type=int, default=2025)
    p.add_argument("--min-games", type=int, default=3,
                   help="skip games where either team has fewer earlier games to sample from")
    p.add_argument("--n-samples", type=int, default=500, help="Monte Carlo samples per team, as in the app")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--wandb-project", default="better-bettor")
    p.add_argument("--wandb-entity", default=None)
    p.add_argument("--wandb-mode", choices=["online", "offline", "disabled"], default="online")
    p.add_argument("--wandb-secret", default=None)
    return p.parse_args(argv)


# --- Predictions, as the regression service makes them --------------------------------

def sample_inputs(history: pd.DataFrame, team: str, opponent: str, cols: list[str],
                  rng: np.random.Generator, n_samples: int) -> pd.DataFrame | None:
    """The same sampling as team_prediction_builder in src/regression_service/predictor.py:
    for each feature, a mixture of normals centred on the team's games and on the games of
    the opponent's opponents, sampled on a 100-point grid. Vectorised, and with a seeded
    generator so a backtest is reproducible. None when there are no games to sample from."""
    own = history.loc[history["Team"] == team, cols]
    opp_ids = history.loc[history["Team"] == opponent, "GameId"]
    vs_opp = history.loc[history["GameId"].isin(opp_ids) & (history["Team"] != opponent), cols]
    pairs = min(len(own), len(vs_opp))          # the app zips the two lists, so it uses this many
    if pairs == 0:
        return None
    lows, highs, sds = history[cols].min(), history[cols].max(), history[cols].std()
    inputs = {}
    for f in cols:
        x = np.linspace(lows[f], highs[f], 100)
        centres = np.concatenate([own[f].to_numpy()[:pairs], vs_opp[f].to_numpy()[:pairs]])
        density = norm.pdf(x[None, :], centres[:, None], sds[f]).sum(axis=0)
        inputs[f] = x[rng.choice(len(x), n_samples, p=density / density.sum())]
    return pd.DataFrame(inputs)


def games_before(team_games: pd.DataFrame, season: int, week: int) -> pd.DataFrame:
    """What the app's data would have held before kickoff: earlier regular-season weeks."""
    return team_games[(team_games["Season"] == season) & (team_games["SeasonType"] == "regular")
                      & (team_games["Week"] < week)]


def replayable(games: pd.DataFrame, season: int) -> pd.DataFrame:
    """The season's games with a line and a final score: the ones a backtest can grade."""
    return games[(games["season"] == season) & games["home_spread"].notna()
                 & games["home_points"].notna() & games["away_points"].notna()]


def predict_games(team_games: pd.DataFrame, games: pd.DataFrame, model, cols: list[str],
                  season: int, min_games: int, n_samples: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for week, week_games in games.sort_values(["week", "game_id"]).groupby("week"):
        history = games_before(team_games, season, week)
        played = history["Team"].value_counts()
        for g in week_games.itertuples():
            if min(played.get(g.home_team, 0), played.get(g.away_team, 0)) < min_games:
                continue
            x_home = sample_inputs(history, g.home_team, g.away_team, cols, rng, n_samples)
            x_away = sample_inputs(history, g.away_team, g.home_team, cols, rng, n_samples)
            if x_home is None or x_away is None:
                continue
            pred_home = float(np.median(model.predict(x_home)))     # the app reports the median
            pred_away = float(np.median(model.predict(x_away)))
            rows.append({**g._asdict(), "pred_home": pred_home, "pred_away": pred_away,
                         "raw_margin": pred_home - pred_away,
                         "actual_margin": g.home_points - g.away_points})
    out = pd.DataFrame(rows).drop(columns="Index", errors="ignore")
    if out.empty:
        raise SystemExit("No games had enough earlier games to predict; check --season and --min-games")
    return out


# --- Betting math, as src/orchestrator/app/betting.py does it ------------------------

def implied_prob(ml: float) -> float:
    return -ml / (-ml + 100) if ml < 0 else 100 / (ml + 100)


def no_vig_home(home_ml: float, away_ml: float) -> float:
    h, a = implied_prob(home_ml), implied_prob(away_ml)
    return h / (h + a)


def win_prob(margin, sd):
    return norm.cdf(np.asarray(margin) / sd)


def payout(price: float) -> float:
    """Profit on a winning $1 bet at American odds."""
    return price / 100 if price > 0 else 100 / -price


def expected_value(p: float, price: float) -> float:
    return p * payout(price) - (1 - p)


def best_bet(g: dict, s: dict) -> dict | None:
    """The app's pick for one game under settings s: the higher-EV of its spread pick and
    moneyline pick (moneylines beyond ML_PRICE_LIMIT left out), or None below MIN_EV."""
    margin = g["raw_margin"] + (0.0 if g["neutral_site"] else s["home_field_pts"])
    edge = margin + g["home_spread"]
    w = s["model_weight"]
    cover = w * float(win_prob(abs(edge), s["margin_sd"])) + (1 - w) * 0.5
    bets = [{"market": "spread", "side": "home" if edge > 0 else "away", "price": SPREAD_PRICE,
             "win_prob": cover, "ev": expected_value(cover, SPREAD_PRICE)}]
    hm, am = g.get("home_moneyline"), g.get("away_moneyline")
    if pd.notna(hm) and pd.notna(am):
        p_home = w * float(win_prob(margin, s["margin_sd"])) + (1 - w) * no_vig_home(hm, am)
        ev_home, ev_away = expected_value(p_home, hm), expected_value(1 - p_home, am)
        side, price, p, ev = ("home", hm, p_home, ev_home) if ev_home >= ev_away else ("away", am, 1 - p_home, ev_away)
        if abs(price) <= ML_PRICE_LIMIT:
            bets.append({"market": "moneyline", "side": side, "price": price, "win_prob": p, "ev": ev})
    bet = max(bets, key=lambda b: b["ev"])
    if bet["ev"] < MIN_EV:
        return None
    return {**bet, "edge_points": abs(edge), "caution": abs(edge) >= CAUTION_EDGE_PTS}


def grade(g: dict, bet: dict) -> float:
    """Profit on a $1 bet: a win pays at its price, a loss costs $1, a push returns the stake."""
    sign = 1 if bet["side"] == "home" else -1
    if bet["market"] == "spread":
        result = sign * (g["actual_margin"] + g["home_spread"])
    else:
        result = sign * g["actual_margin"]
    return payout(bet["price"]) if result > 0 else (-1.0 if result < 0 else 0.0)


def summarize(bets: list[dict]) -> dict:
    n = len(bets)
    wins = sum(b["profit"] > 0 for b in bets)
    losses = sum(b["profit"] < 0 for b in bets)
    profit = sum(b["profit"] for b in bets)
    return {"bets": n, "wins": wins, "losses": losses, "pushes": n - wins - losses,
            "win_rate": round(wins / (wins + losses), 3) if wins + losses else None,
            "profit_per_$1": round(profit, 2), "roi": round(profit / n, 3) if n else None,
            "avg_expected_ev": round(float(np.mean([b["ev"] for b in bets])), 3) if n else None}


def replay(games: pd.DataFrame, s: dict) -> dict:
    """Every bet the app would have made under settings s, graded, overall and by group."""
    bets = []
    for g in games.to_dict("records"):
        bet = best_bet(g, s)
        if bet:
            bets.append({**bet, "game_id": g["game_id"], "profit": grade(g, bet)})
    by_ev = {f"{lo:.2f}+" if hi == math.inf else f"{lo:.2f}-{hi:.2f}":
             summarize([b for b in bets if lo <= b["ev"] < hi]) for lo, hi in EV_BUCKETS}
    return {
        "settings": s,
        "all": summarize(bets),
        "by_market": {m: summarize([b for b in bets if b["market"] == m]) for m in ("spread", "moneyline")},
        "by_ev": by_ev,
        "caution": summarize([b for b in bets if b["caution"]]),
        "not_caution": summarize([b for b in bets if not b["caution"]]),
    }, bets


# --- Calibration ----------------------------------------------------------------------

def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def calibrate(games: pd.DataFrame) -> tuple[dict, dict]:
    home = ~games["neutral_site"].astype(bool)
    resid = games["actual_margin"] - games["raw_margin"]
    hfa = float(resid[home].mean())
    margin = games["raw_margin"] + np.where(home, hfa, 0.0)
    sd = float(np.std(games["actual_margin"] - margin, ddof=1))

    priced = games.dropna(subset=["home_moneyline", "away_moneyline"])
    priced = priced[priced["actual_margin"] != 0]
    y = (priced["actual_margin"] > 0).to_numpy(dtype=float)
    p_model = win_prob(margin[priced.index], sd)
    p_market = np.array([no_vig_home(h, a) for h, a in zip(priced["home_moneyline"], priced["away_moneyline"])])
    grid = {round(w, 2): log_loss(w * p_model + (1 - w) * p_market, y) for w in np.arange(0, 1.0001, 0.05)}
    weight = min(grid, key=grid.get)

    settings = {"home_field_pts": round(hfa, 2), "margin_sd": round(sd, 2), "model_weight": weight}
    diagnostics = {
        "margin_bias_neutral_sites": round(float(resid[~home].mean()), 2) if (~home).any() else None,
        "neutral_site_games": int((~home).sum()),
        "log_loss_by_model_weight": {str(w): round(v, 4) for w, v in grid.items()},
        "log_loss_market_only": round(grid[0.0], 4),
        "log_loss_model_only": round(grid[1.0], 4),
    }
    return settings, diagnostics


def accuracy(games: pd.DataFrame, s: dict) -> dict:
    """How close the model's margins were to the result, next to the market's."""
    margin = games["raw_margin"] + np.where(games["neutral_site"].astype(bool), 0.0, s["home_field_pts"])
    edge = margin + games["home_spread"]
    cover = games["actual_margin"] + games["home_spread"]
    decided = (cover != 0) & (edge != 0)
    return {
        "model_margin_mae": round(float((games["actual_margin"] - margin).abs().mean()), 2),
        "market_margin_mae": round(float((games["actual_margin"] + games["home_spread"]).abs().mean()), 2),
        "model_vs_market_gap_mae": round(float(edge.abs().mean()), 2),
        "ats_pick_rate_all_games": round(float((np.sign(edge) == np.sign(cover))[decided].mean()), 3),
        "straight_up_rate": round(float((np.sign(margin) == np.sign(games["actual_margin"])).mean()), 3),
    }


def check_holdout(model_dir: str, season: int):
    """Refuse a model that trained on the season being replayed: the results would look far too good."""
    try:
        config = json.loads(read_bytes(f"{model_dir.rstrip('/')}/metrics.json"))["config"]
    except FileNotFoundError:
        print("Warning: no metrics.json next to the model, so it can't be checked for leakage")
        return
    if config.get("split") != "season" or int(config.get("test_season")) != season:
        raise SystemExit(f"The model was trained with split={config.get('split')} test_season="
                         f"{config.get('test_season')}; it must hold out season {season} to backtest it")


def main(argv=None) -> dict:
    args = parse_args(argv)
    check_holdout(args.model_dir, args.season)
    team_games, stats_sha = read_data(args.team_games_uri)
    games, games_sha = read_data(args.games_uri)
    games = replayable(games, args.season)
    model = joblib.load(io.BytesIO(read_bytes(f"{args.model_dir.rstrip('/')}/model.joblib")))
    cols = json.loads(read_bytes(f"{args.model_dir.rstrip('/')}/feature_columns.json"))

    load_wandb_key(args.wandb_secret)
    run = wandb.init(project=args.wandb_project, entity=args.wandb_entity, mode=args.wandb_mode,
                     job_type="backtest", config={**vars(args), "team_games_sha256": stats_sha,
                                                  "games_sha256": games_sha,
                                                  "git_sha": os.getenv("GIT_SHA", "unknown")})

    predicted = predict_games(team_games, games, model, cols, args.season,
                              args.min_games, args.n_samples, args.seed)
    calibrated, diagnostics = calibrate(predicted)
    current_results, _ = replay(predicted, CURRENT)
    calibrated_results, bets = replay(predicted, calibrated)

    report = {
        "season": args.season,
        "games": {"with_lines": len(games), "predicted": len(predicted),
                  "first_week": int(predicted["week"].min()), "last_week": int(predicted["week"].max())},
        "accuracy": {"current": accuracy(predicted, CURRENT), "calibrated": accuracy(predicted, calibrated)},
        "calibration": {"settings": calibrated, "diagnostics": diagnostics},
        "betting": {"current": current_results, "calibrated": calibrated_results},
        "note": "Calibrated settings are fit and replayed on the same season, so their betting results are optimistic.",
    }
    calibration = {**calibrated, "season": args.season, "games": len(predicted), "model_dir": args.model_dir,
                   "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    per_game = predicted
    if bets:      # with a model weight of 0 the app trusts the market completely and never bets
        picks = pd.DataFrame(bets).add_prefix("bet_").rename(columns={"bet_game_id": "game_id"})
        per_game = predicted.merge(picks, on="game_id", how="left")

    files = {
        "calibration.json": json.dumps(calibration, indent=2).encode(),
        "backtest_report.json": json.dumps(report, indent=2).encode(),
        "backtest_games.csv": per_game.to_csv(index=False).encode(),
    }
    save_outputs(files, args.output_dir)

    run.log({"games_predicted": len(predicted),
             **{f"calibration/{k}": v for k, v in calibrated.items()},
             **{f"accuracy/{k}": v for k, v in report["accuracy"]["calibrated"].items()},
             **{f"betting_{name}/{k}": v for name, r in report["betting"].items()
                for k, v in r["all"].items() if v is not None}})
    if args.wandb_mode != "disabled":
        run.log({"backtest_games": wandb.Table(dataframe=per_game)})
        artifact = wandb.Artifact("strategy-calibration", type="calibration", metadata=calibration)
        with tempfile.TemporaryDirectory() as d:
            save_outputs(files, d)
            artifact.add_dir(d)
            run.log_artifact(artifact)
    run.finish()
    print(json.dumps({k: report[k] for k in ("games", "accuracy", "calibration")}, indent=2))
    for name, r in report["betting"].items():
        print(name, json.dumps(r["all"]))
    return report


if __name__ == "__main__":
    main()
