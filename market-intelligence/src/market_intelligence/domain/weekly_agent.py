"""Chronological calibration, paper risk simulation, Q-learning, and contextual bandits."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import heapq
from hashlib import sha256
import json
import math
from typing import Iterable

import numpy as np

from market_intelligence.domain.gameday import MIN_TRAIN_GAMES, _fit, _predict

UTC = timezone.utc
DATA_VINTAGE_POLICY = "current_revision_backtest"
COMPLETION_GUARD = timedelta(hours=24)
INITIAL_BANKROLL = 100.0
WEEKLY_CVAR_LIMIT = 30.0
RISK_CONFIDENCE = 0.95
MIN_CALIBRATION_GAMES = 100
MIN_HELDOUT_GAMES = 100
MODEL_VERSION = "margin-residual-calibrator-qlearning-v3-contextual-ts"
MAX_STAKE_UNITS = 5
ACTION_ORDER = ["abstain"] + [f"{i}_units" for i in range(1, MAX_STAKE_UNITS + 1)]
CONTEXTUAL_TS_STRATEGY_ID = "linear_contextual_ts"
CONTEXTUAL_TS_ARTIFACT_SCHEMA = "linear-contextual-ts-v1"
CONTEXTUAL_TS_FEATURE_SCHEMA = "pregame-market-context-v1"
CONTEXTUAL_TS_FEATURES = [
    "intercept", "side_oriented_forecast_margin", "model_probability",
    "market_probability", "expected_value", "log_win_payout", "side",
    "market", "push_probability",
]
CONTEXTUAL_TS_SCALERS = {
    "side_oriented_forecast_margin": {"transform": "tanh(x / 14)", "range": [-1, 1]},
    "model_probability": {"transform": "2p - 1", "range": [-1, 1]},
    "market_probability": {"transform": "2p - 1", "range": [-1, 1]},
    "expected_value": {"transform": "tanh(x / 1.5)", "range": [-1, 1]},
    "log_win_payout": {"transform": "tanh(log1p(x) / 2)", "range": [0, 1]},
    "side": {"transform": "home=1, away=-1", "range": [-1, 1]},
    "market": {"transform": "spread=1, moneyline=-1", "range": [-1, 1]},
    "push_probability": {"transform": "identity", "range": [0, 1]},
}
CONTEXTUAL_TS_PARAMETERS = {
    "prior_precision": 1.0,
    "reward": "settled net profit per $1 unit; loss=-1, push=0, win=American-odds net",
    "likelihood": "regularized linear Gaussian with market-implied heteroskedastic observation variance",
    "feedback": "full_information_outcome_assisted",
    "settlement_delay_hours": 24,
    "within_week_updates": "only outcomes settled before the next quote cutoff",
    "risk_estimator": "empirical joint-contest scenarios, independent contests",
    "serving_exploration": "disabled; deterministic posterior-mean selection for paper preview",
    "data_vintage_policy": DATA_VINTAGE_POLICY,
}
CONTEXTUAL_TS_TRAINING_RISK_STD_LIMIT = 1.0


def _finite(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def american_profit(price, outcome: str, stake: float = 1.0) -> float | None:
    odds = _finite(price)
    if odds is None or odds != int(odds) or abs(odds) < 100:
        return None
    if outcome == "loss":
        return -stake
    if outcome == "push":
        return 0.0
    if outcome != "win":
        return None
    return stake * (odds / 100 if odds > 0 else 100 / abs(odds))


def implied_probability(home_price, away_price) -> float | None:
    prices = [_finite(home_price), _finite(away_price)]
    if any(p is None or p != int(p) or abs(p) < 100 for p in prices):
        return None
    raw = [100 / (p + 100) if p > 0 else abs(p) / (abs(p) + 100) for p in prices]
    return raw[0] / sum(raw)


def _completed_games(games: Iterable[dict]) -> list[dict]:
    result = []
    for game in games:
        kickoff = game.get("commence_time")
        home, away = _finite(game.get("home_score")), _finite(game.get("away_score"))
        if (
            game.get("completed") is not True
            or game.get("mapping_status", "exact") not in {"exact", "reconciled"}
            or not isinstance(kickoff, datetime)
            or kickoff.tzinfo is None
            or home is None or away is None
            or home < 0 or away < 0
            or home != int(home) or away != int(away)
            or not game.get("home_team") or not game.get("away_team")
        ):
            continue
        result.append({**game, "home_score": int(home), "away_score": int(away)})
    return sorted(result, key=lambda g: (g["commence_time"], str(g.get("game_id", ""))))


def walk_forward_margin_forecasts(
    games: Iterable[dict], *, minimum_train_games: int = MIN_TRAIN_GAMES,
    team_minimum: int = 5, completion_guard: timedelta = COMPLETION_GUARD,
) -> list[dict]:
    """Forecast each season using only games completed at least 24h before that season."""
    completed = _completed_games(games)
    seasons: dict[int, list[dict]] = defaultdict(list)
    for game in completed:
        seasons[game["commence_time"].year].append(game)
    results = []
    for season in sorted(seasons):
        test = seasons[season]
        first_kickoff = test[0]["commence_time"]
        train = [
            game for game in completed
            if game["commence_time"] < first_kickoff
            and game["commence_time"] + completion_guard <= first_kickoff
        ]
        if len(train) < minimum_train_games:
            continue
        teams = sorted({team for game in train for team in (game["home_team"], game["away_team"])})
        counts = defaultdict(int)
        for game in train:
            counts[game["home_team"]] += 1
            counts[game["away_team"]] += 1
        coefficients = _fit(train, teams)
        if coefficients is None:
            continue
        for game in test:
            if counts[game["home_team"]] < team_minimum or counts[game["away_team"]] < team_minimum:
                continue
            prediction = _predict(game, teams, coefficients)
            if prediction is None:
                continue
            home = max(0.0, float(prediction[0]))
            away = max(0.0, float(prediction[1]))
            if not all(math.isfinite(x) for x in (home, away)):
                continue
            results.append({
                "game_id": game.get("game_id"),
                "canonical_contest_id": game.get("canonical_contest_id", game.get("game_id")),
                "kickoff": game["commence_time"],
                "forecast_margin": home - away,
                "actual_margin": game["home_score"] - game["away_score"],
                "home_spread": game.get("home_spread"),
                "home_h2h_price": game.get("home_h2h_price"),
                "away_h2h_price": game.get("away_h2h_price"),
                "home_spread_price": game.get("home_spread_price"),
                "away_spread_price": game.get("away_spread_price"),
                "source_cutoff": first_kickoff - completion_guard,
                "training_games": len(train),
                "training_last_kickoff": train[-1]["commence_time"],
                "data_vintage_policy": DATA_VINTAGE_POLICY,
            })
    return results


def _probability(residuals: np.ndarray, forecast_margin: float, boundary: float) -> tuple[float, float]:
    adjusted = residuals + forecast_margin + boundary
    wins = int(np.count_nonzero(adjusted > 0))
    pushes = int(np.count_nonzero(adjusted == 0))
    total = max(1, len(adjusted))
    return (wins + 0.5) / (total + 1), pushes / total


def _binary_metrics(probabilities: list[float], outcomes: list[int]) -> dict:
    if not outcomes:
        return {"n": 0, "brier": None, "log_loss": None, "ece": None}
    p = np.clip(np.asarray(probabilities, dtype=np.float64), 1e-8, 1 - 1e-8)
    y = np.asarray(outcomes, dtype=np.float64)
    brier = float(np.mean((p - y) ** 2))
    log_loss = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    ece = 0.0
    for low in np.linspace(0, 0.9, 10):
        mask = (p >= low) & (p < low + 0.1)
        if mask.any():
            ece += float(mask.mean() * abs(p[mask].mean() - y[mask].mean()))
    return {"n": len(y), "brier": brier, "log_loss": log_loss, "ece": ece}


def _week_key(value: datetime) -> str:
    year, week, _ = value.isocalendar()
    return f"{year}-W{week:02d}"


def week_block_bootstrap(
    weekly_values: dict[str, float], *, seed: int = 42, draws: int = 2000,
) -> dict:
    if len(weekly_values) < 2:
        return {"weeks": len(weekly_values), "lower_95": None, "upper_95": None,
                "method": "weekly block bootstrap; at least two blocks required"}
    blocks = np.asarray(list(weekly_values.values()), dtype=np.float64)
    rng = np.random.default_rng(seed)
    estimates = np.empty(draws, dtype=np.float64)
    for index in range(draws):
        estimates[index] = rng.choice(blocks, size=len(blocks), replace=True).mean()
    return {
        "weeks": len(blocks),
        "lower_95": float(np.quantile(estimates, 0.025)),
        "upper_95": float(np.quantile(estimates, 0.975)),
        "method": "two-sided 95% percentile bootstrap over UTC ISO-week profit blocks",
    }


def fit_margin_calibrator(
    rows: Iterable[dict], *, min_calibration_games: int = MIN_CALIBRATION_GAMES,
    min_heldout_games: int = MIN_HELDOUT_GAMES, seed: int = 42,
) -> dict:
    """Fit empirical residual probabilities, preserving a later chronological test block."""
    valid = []
    seen = set()
    for row in rows:
        kickoff = row.get("kickoff")
        margin, actual = _finite(row.get("forecast_margin")), _finite(row.get("actual_margin"))
        key = row.get("canonical_contest_id", row.get("game_id"))
        if (
            not isinstance(kickoff, datetime) or kickoff.tzinfo is None
            or margin is None or actual is None or not key or key in seen
        ):
            continue
        seen.add(key)
        valid.append({**row, "forecast_margin": margin, "actual_margin": actual})
    valid.sort(key=lambda r: (r["kickoff"], str(r.get("game_id", ""))))
    split = len(valid) * 7 // 10
    calibration, heldout = valid[:split], valid[split:]
    if len(calibration) < min_calibration_games or len(heldout) < min_heldout_games:
        return {
            "model_version": MODEL_VERSION, "status": "blocked",
            "reason": "Insufficient chronological calibration or heldout games; recommendations abstain.",
            "calibration_games": len(calibration), "heldout_games": len(heldout),
            "data_vintage_policy": DATA_VINTAGE_POLICY, "residuals": [],
        }
    calibration_residuals = np.asarray(
        [r["actual_margin"] - r["forecast_margin"] for r in calibration], dtype=np.float64
    )
    ml_p, ml_y, market_p, market_y = [], [], [], []
    spread_p, spread_y, spread_market_p, spread_market_y = [], [], [], []
    weekly_delta: dict[str, float] = defaultdict(float)
    weekly_count: dict[str, int] = defaultdict(int)
    for row in heldout:
        margin = row["forecast_margin"]
        p_home, _ = _probability(calibration_residuals, margin, 0.0)
        home_won = int(row["actual_margin"] > 0)
        ml_p.append(p_home)
        ml_y.append(home_won)
        market_home = implied_probability(row.get("home_h2h_price"), row.get("away_h2h_price"))
        if market_home is not None:
            market_p.append(market_home)
            market_y.append(home_won)
            wk = _week_key(row["kickoff"])
            weekly_delta[wk] += (market_home - home_won) ** 2 - (p_home - home_won) ** 2
            weekly_count[wk] += 1
        line = _finite(row.get("home_spread"))
        if line is None:
            continue
        p_cover, _ = _probability(calibration_residuals, margin, line)
        adjusted = row["actual_margin"] + line
        if adjusted == 0:
            continue
        spread_p.append(p_cover)
        spread_y.append(int(adjusted > 0))
        p_market = implied_probability(
            row.get("home_spread_price"), row.get("away_spread_price")
        )
        if p_market is not None:
            spread_market_p.append(p_market)
            spread_market_y.append(int(adjusted > 0))
    ml_metrics = _binary_metrics(ml_p, ml_y)
    market_metrics = _binary_metrics(market_p, market_y)
    spread_metrics = _binary_metrics(spread_p, spread_y)
    spread_market_metrics = _binary_metrics(spread_market_p, spread_market_y)
    weekly_delta = {
        key: weekly_delta[key] / weekly_count[key] for key in weekly_count if weekly_count[key]
    }
    uncertainty = week_block_bootstrap(weekly_delta, seed=seed)
    sufficient = (
        len(calibration) >= min_calibration_games
        and len(heldout) >= min_heldout_games
        and ml_metrics["n"] >= min_heldout_games
        and market_metrics["n"] >= min_heldout_games
    )
    calibrated_better = (
        sufficient and ml_metrics["brier"] <= market_metrics["brier"] + 0.005
        and ml_metrics["ece"] <= 0.10
        and uncertainty["lower_95"] is not None and uncertainty["lower_95"] >= 0
    )
    all_residuals = np.asarray(
        [r["actual_margin"] - r["forecast_margin"] for r in valid], dtype=np.float64
    )
    training = {
        "games": len(valid), "calibration_games": len(calibration),
        "heldout_games": len(heldout), "start": valid[0]["kickoff"].isoformat(),
        "calibration_end": calibration[-1]["kickoff"].isoformat(),
        "heldout_start": heldout[0]["kickoff"].isoformat(),
        "end": valid[-1]["kickoff"].isoformat(),
    }
    data_hash = sha256(json.dumps(
        [(r.get("game_id"), r.get("canonical_contest_id"), r["kickoff"].isoformat(),
          r["forecast_margin"], r["actual_margin"], r.get("home_spread"),
          r.get("home_h2h_price"), r.get("away_h2h_price"),
          r.get("home_spread_price"), r.get("away_spread_price"))
         for r in valid], separators=(",", ":"), sort_keys=True,
    ).encode()).hexdigest()
    return {
        "model_version": MODEL_VERSION,
        "status": "promoted" if calibrated_better else "research_only",
        "promotion_reason": (
            "Chronological market benchmark and week-block calibration gates passed."
            if calibrated_better else
            "Promotion blocked: model must beat the market-probability benchmark with adequate "
            "week-block uncertainty and calibration; results are research-only."
        ),
        "data_vintage_policy": DATA_VINTAGE_POLICY,
        "data_sha256": data_hash,
        "training": training,
        "probability_metrics": {
            "moneyline_model": ml_metrics, "moneyline_market": market_metrics,
            "spread_model": spread_metrics, "spread_market": spread_market_metrics,
        },
        "week_block_uncertainty": uncertainty,
        "evaluation": {
            "method": "chronological 70/30 calibration/test split; empirical residual CDF; ties/pushes excluded for spread metrics",
            "market_brier_delta_positive_is_better": True,
            "moneyline_market_brier_delta": (
                market_metrics["brier"] - ml_metrics["brier"]
                if market_metrics["brier"] is not None and ml_metrics["brier"] is not None else None
            ),
        },
        "residuals": all_residuals.tolist(),
        "calibration_residuals": calibration_residuals.tolist(),
    }


def probabilities(model: dict, forecast_margin: float, home_spread: float | None = None) -> dict:
    residuals = np.asarray(model.get("residuals", []), dtype=np.float64)
    if model.get("status") != "promoted" or not len(residuals) or not np.isfinite(residuals).all():
        return {"home_win": None, "away_win": None, "home_cover": None,
                "away_cover": None, "push": None, "eligible": False}
    p_home, _ = _probability(residuals, float(forecast_margin), 0.0)
    result = {"home_win": p_home, "away_win": 1.0 - p_home, "home_cover": None,
              "away_cover": None, "push": None, "eligible": True}
    if home_spread is not None and math.isfinite(float(home_spread)):
        p_cover, push = _probability(residuals, float(forecast_margin), float(home_spread))
        result.update(home_cover=p_cover, away_cover=max(0.0, 1.0 - p_cover - push), push=push)
    return result


def _row_outcome(margin: float, bet: dict) -> str:
    side, market = bet.get("side"), bet.get("market")
    if market == "moneyline":
        if margin == 0:
            return "push"
        won = margin > 0 if side == "home" else margin < 0
        return "win" if won else "loss"
    adjusted = margin + float(bet["home_spread"])
    if adjusted == 0:
        return "push"
    won = adjusted > 0 if side == "home" else adjusted < 0
    return "win" if won else "loss"


def joint_scenario_profits(
    bets: Iterable[dict], residuals: Iterable[float], *, scenarios: int = 10000,
    seed: int = 42,
) -> np.ndarray:
    """Share one sampled game margin across all bets on a contest; games are independent."""
    bets = list(bets)
    errors = np.asarray(list(residuals), dtype=np.float64)
    if not bets:
        return np.zeros(scenarios, dtype=np.float64)
    if not len(errors) or not np.isfinite(errors).all():
        raise ValueError("finite calibrated residual scenarios are required")
    if scenarios < 100:
        raise ValueError("at least 100 scenarios are required")
    by_game: dict[str, list[dict]] = defaultdict(list)
    for bet in bets:
        key = str(bet.get("canonical_contest_id") or bet.get("contest_id") or "")
        if not key:
            raise ValueError("every bet requires a canonical contest id")
        by_game[key].append(bet)
    profits = np.zeros(scenarios, dtype=np.float64)
    for contest_id, group in sorted(by_game.items()):
        means = [float(row["forecast_margin"]) for row in group]
        if not all(math.isfinite(value) for value in means):
            raise ValueError("all bets on a contest require finite forecast means")
        mean = float(np.mean(means))
        seed_bytes = sha256(contest_id.encode()).digest()[:8]
        contest_seed = (seed ^ int.from_bytes(seed_bytes, "big")) % (2**63 - 1)
        rng = np.random.default_rng(contest_seed)
        sampled = mean + errors[rng.integers(0, len(errors), size=scenarios)]
        for bet in group:
            side = bet.get("side")
            market = bet.get("market")
            price = _finite(bet.get("american_odds"))
            stake = _finite(bet.get("stake_units", 1))
            if (
                side not in {"home", "away"} or market not in {"moneyline", "spread"}
                or price is None or price != int(price) or abs(price) < 100
                or stake is None or stake < 1 or stake != int(stake)
            ):
                raise ValueError("invalid paper selection in portfolio")
            if market == "moneyline":
                home_wins, away_wins = sampled > 0, sampled < 0
                won = home_wins if side == "home" else away_wins
                pushed = sampled == 0
            else:
                line = _finite(bet.get("home_spread"))
                if line is None:
                    raise ValueError("spread bets require a finite home line")
                adjusted = sampled + line
                home_covers, away_covers = adjusted > 0, adjusted < 0
                won = home_covers if side == "home" else away_covers
                pushed = adjusted == 0
            win_profit = float(american_profit(price, "win", stake))
            profits += np.where(won, win_profit, np.where(pushed, 0.0, -stake))
    return profits


def estimate_cvar95(profits: Iterable[float], *, confidence: float = RISK_CONFIDENCE) -> dict:
    values = np.asarray(list(profits), dtype=np.float64)
    if not len(values) or not np.isfinite(values).all() or not 0 < confidence < 1:
        raise ValueError("finite scenario profits and a confidence in (0,1) are required")
    losses = np.maximum(0.0, -values)
    tail_count = max(1, math.ceil((1.0 - confidence) * len(losses)))
    worst = np.sort(losses)[-tail_count:]
    return {
        "confidence": confidence, "scenario_count": len(values),
        "var_loss": float(np.quantile(losses, confidence, method="higher")),
        "cvar_loss": float(worst.mean()), "tail_scenarios": tail_count,
        "mean_profit": float(values.mean()),
        "max_scenario_loss": float(losses.max()),
        "method": "empirical joint scenarios; 95% CVaR is tail-average estimated loss, not a hard maximum-loss guarantee",
    }


def gate_new_bets(
    candidates: Iterable[dict], committed: Iterable[dict], residuals: Iterable[float], *,
    bankroll: float = INITIAL_BANKROLL, limit: float = WEEKLY_CVAR_LIMIT,
    scenarios: int = 10000, seed: int = 42,
) -> dict:
    existing = [dict(bet) for bet in committed]
    available = _finite(bankroll)
    if available is None or available < 0 or available > INITIAL_BANKROLL * 100:
        raise ValueError("bankroll must be finite and nonnegative")
    if not math.isfinite(limit) or limit <= 0:
        raise ValueError("CVaR threshold must be positive")
    committed_stake = sum(float(b.get("stake_units", 1)) for b in existing)
    current = estimate_cvar95(joint_scenario_profits(
        existing, residuals, scenarios=scenarios, seed=seed,
    ))
    decisions = []
    accepted = []
    reason = "accepted"
    if current["cvar_loss"] > limit:
        reason = "existing_risk_breach_no_new_bets"
    elif committed_stake >= available:
        reason = "insufficient_available_bankroll"
    order = sorted(candidates, key=lambda c: (-float(c.get("expected_value") or 0), str(c.get("id") or c.get("row_key") or "")))
    active = existing.copy()
    for candidate in order:
        decision = {**candidate, "stake_units": 0, "risk_gate": "abstain"}
        if reason != "accepted":
            decision["reason"] = reason
            decisions.append(decision)
            continue
        if candidate.get("policy_action") != "bet":
            decision["reason"] = candidate.get("no_bet_reason", "policy_abstain")
            decisions.append(decision)
            continue
        if available - committed_stake < 1:
            decision["reason"] = "insufficient_available_bankroll"
            decisions.append(decision)
            continue
        proposed = candidate.get("stake_units", 1)
        if isinstance(proposed, bool) or not isinstance(proposed, int) or not 1 <= proposed <= MAX_STAKE_UNITS:
            raise ValueError("proposed stake must be an integer from 1 to 5")
        affordable = min(proposed, max(0, math.floor(available - committed_stake)))
        # Test every size: hedges can make portfolio CVaR non-monotonic.
        best, best_risk = 0, None
        for units in range(1, affordable + 1):
            trial_risk = estimate_cvar95(joint_scenario_profits(
                [*active, {**candidate, "stake_units": units}],
                residuals, scenarios=scenarios, seed=seed,
            ))
            if trial_risk["cvar_loss"] <= limit:
                best, best_risk = units, trial_risk
        if not best:
            decision["reason"] = "estimated_weekly_cvar_limit"
        else:
            decision.update(stake_units=best, risk_gate="accepted", reason=None,
                            projected_cvar95_loss=best_risk["cvar_loss"])
            accepted_bet = {**candidate, "stake_units": best}
            active.append(accepted_bet)
            accepted.append(accepted_bet)
            committed_stake += best
        decisions.append(decision)
    final = estimate_cvar95(joint_scenario_profits(
        active, residuals, scenarios=scenarios, seed=seed,
    ))
    return {
        "decisions": decisions, "accepted": accepted,
        "committed_stake_units": committed_stake,
        "bankroll": available, "available_bankroll": max(0.0, available - committed_stake),
        "risk_window_days": 7, "risk_budget_limit": limit,
        "risk_budget_is_hard_loss_cap": False, "estimated_portfolio_risk": final,
        "existing_risk_breach": current["cvar_loss"] > limit,
    }


def expected_value(candidate: dict, p_win: float) -> float | None:
    win = american_profit(candidate.get("american_odds"), "win")
    if win is None or not 0 <= p_win <= 1:
        return None
    p_push = float(candidate.get("p_push", 0.0))
    if not 0 <= p_push <= 1 or p_win + p_push > 1:
        return None
    p_loss = 1.0 - p_win - p_push
    return p_win * win - p_loss


def baseline_ev_action(candidate: dict) -> str:
    value = candidate.get("expected_value")
    return "bet" if value is not None and math.isfinite(float(value)) and float(value) > 0 else "abstain"


def _edge_bucket(value: float) -> int:
    cuts = (-0.25, -0.10, 0.0, 0.05, 0.10, 0.20, 0.40)
    return int(np.searchsorted(cuts, value, side="right"))


def _state(candidate: dict, exposed: int, remaining: int) -> tuple[int, int, int]:
    edge = float(candidate.get("expected_value", 0.0))
    return _edge_bucket(edge), min(7, exposed // 4), min(7, remaining // 3)


def train_q_learning(
    rows: Iterable[dict], *, episodes: int = 3000, seed: int = 42,
    alpha: float = 0.15, gamma: float = 0.95, epsilon: float = 0.2,
) -> dict:
    """Train a finite-horizon tabular Q-learner on dated, resolved paper opportunities."""
    data = [dict(r) for r in rows if r.get("outcome") in {"win", "loss", "push"}]
    if len(data) < 10:
        return {"status": "blocked", "reason": "At least 10 resolved training opportunities are required.",
                "training_rows": len(data), "q_values": {}}
    data.sort(key=lambda r: (r["kickoff"], str(r.get("id", ""))))
    weeks: dict[str, list[dict]] = defaultdict(list)
    for row in data:
        weeks[_week_key(row["kickoff"])].append(row)
    if len(weeks) < 2:
        return {"status": "blocked", "reason": "At least two chronological week blocks are required.",
                "training_rows": len(data), "q_values": {}}
    rng = np.random.default_rng(seed)
    q = np.zeros((8, 8, 8, len(ACTION_ORDER)), dtype=np.float64)
    blocks = list(weeks.values())
    for _ in range(episodes):
        sequence = blocks[int(rng.integers(0, len(blocks)))]
        exposed = 0
        for index, row in enumerate(sequence):
            candidate = {**row, "expected_value": float(row.get("expected_value", 0))}
            state = _state(candidate, exposed, len(sequence) - index)
            max_action = min(MAX_STAKE_UNITS, int(INITIAL_BANKROLL) - exposed)
            if rng.random() < epsilon:
                action = int(rng.integers(0, max_action + 1))
            else:
                action = int(np.argmax(q[state][:max_action + 1]))
            reward = american_profit(row.get("american_odds"), row["outcome"], action) if action else 0.0
            reward = float(reward or 0.0)
            if action:
                exposed += action
            target = reward
            if index + 1 < len(sequence):
                next_state = _state(sequence[index + 1], exposed, len(sequence) - index - 1)
                next_max = min(MAX_STAKE_UNITS, int(INITIAL_BANKROLL) - exposed)
                target += gamma * float(np.max(q[next_state][:next_max + 1]))
            q[state + (action,)] += alpha * (target - q[state + (action,)])
    serialized = q.tolist()
    return {
        "status": "research_only", "model_version": MODEL_VERSION,
        "algorithm": "tabular off-policy Q-learning; finite weekly horizon; discrete EV/exposure/time state",
        "seed": seed, "episodes": episodes, "gamma": gamma, "alpha": alpha,
        "epsilon": epsilon, "training_rows": len(data), "training_weeks": len(weeks),
        "state_shape": list(q.shape[:-1]), "action_order": ACTION_ORDER,
        "q_values": serialized,
        "data_sha256": sha256(json.dumps(
            [(r.get("id"), _week_key(r["kickoff"]), r["expected_value"], r["outcome"]) for r in data],
            sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest(),
    }


def compatible_policy(policy: dict) -> bool:
    if policy.get("action_order") != ACTION_ORDER or policy.get("state_shape") != [8, 8, 8]:
        return False
    try:
        q = np.asarray(policy.get("q_values"), dtype=np.float64)
        return q.shape == (8, 8, 8, len(ACTION_ORDER)) and bool(np.isfinite(q).all())
    except (TypeError, ValueError):
        return False


def q_learning_action(policy: dict, candidate: dict, *, exposed: int, remaining: int) -> int:
    if policy.get("status") not in {"research_only", "promoted"} or not policy.get("q_values"):
        return 0
    if _finite(candidate.get("expected_value")) is None or float(candidate["expected_value"]) <= 0:
        return 0
    if not compatible_policy(policy):
        return 0
    q = np.asarray(policy["q_values"], dtype=np.float64)
    state = _state(candidate, exposed, remaining)
    max_action = max(0, min(MAX_STAKE_UNITS, int(INITIAL_BANKROLL) - exposed))
    return int(np.argmax(q[state][:max_action + 1]))


def _raw_implied_probability(price) -> float | None:
    odds = _finite(price)
    if odds is None or odds != int(odds) or abs(odds) < 100:
        return None
    return 100 / (odds + 100) if odds > 0 else abs(odds) / (abs(odds) + 100)


def contextual_features(candidate: dict, side: str) -> list[float] | None:
    """Build bounded pregame-only context for one side of one quoted opportunity."""
    if side not in {"home", "away"}:
        return None
    prices = candidate.get("side_prices") or {}
    probabilities_by_side = candidate.get("side_probabilities") or {}
    price = _finite(prices.get(side))
    probability = _finite(probabilities_by_side.get(side))
    margin = _finite(candidate.get("forecast_margin"))
    if price is None or probability is None or margin is None or not 0 <= probability <= 1:
        if candidate.get("side") == side:
            price = _finite(candidate.get("american_odds"))
            probability = _finite(candidate.get("p_win"))
            margin = _finite(candidate.get("forecast_margin"))
    if (
        price is None or price != int(price) or abs(price) < 100
        or probability is None or not 0 <= probability <= 1 or margin is None
    ):
        return None
    market_prices = [_finite(prices.get("home")), _finite(prices.get("away"))]
    market_probability = (
        implied_probability(*market_prices)
        if all(value is not None for value in market_prices) else None
    )
    if market_probability is None:
        market_probability = _raw_implied_probability(price)
    if market_probability is None:
        return None
    if side == "away":
        market_probability = 1.0 - market_probability
    push = _finite(candidate.get("p_push", 0.0)) or 0.0
    push = min(1.0, max(0.0, push))
    value = expected_value(
        {"american_odds": price, "p_push": push}, probability,
    )
    win_payout = american_profit(price, "win")
    if value is None or win_payout is None:
        return None
    vector = [
        1.0,
        math.tanh((margin if side == "home" else -margin) / 14.0),
        2.0 * probability - 1.0,
        2.0 * market_probability - 1.0,
        math.tanh(value / 1.5),
        math.tanh(math.log1p(max(0.0, win_payout)) / 2.0),
        1.0 if side == "home" else -1.0,
        1.0 if candidate.get("market") == "spread" else -1.0,
        push,
    ]
    if len(vector) != len(CONTEXTUAL_TS_FEATURES) or not np.isfinite(vector).all():
        return None
    return [float(item) for item in vector]


def _observation_variance(candidate: dict, side: str) -> float:
    features = contextual_features(candidate, side)
    if features is None:
        raise ValueError("invalid_contextual_ts_observation")
    odds = _finite((candidate.get("side_prices") or {}).get(side))
    if odds is None and candidate.get("side") == side:
        odds = _finite(candidate.get("american_odds"))
    win = american_profit(odds, "win")
    prices = candidate.get("side_prices") or {}
    market_home = implied_probability(prices.get("home"), prices.get("away"))
    if market_home is None:
        market_home = _raw_implied_probability(odds)
        if side == "away" and market_home is not None:
            market_home = 1.0 - market_home
    elif side == "away":
        market_home = 1.0 - market_home
    probability = min(1.0, max(0.0, float(market_home or 0.5)))
    push = min(1.0, max(0.0, float(candidate.get("p_push", 0.0) or 0.0)))
    loss_probability = max(0.0, 1.0 - probability - push)
    mean = probability * float(win) - loss_probability
    variance = (
        probability * (float(win) - mean) ** 2
        + loss_probability * (-1.0 - mean) ** 2
        + push * mean**2
    )
    if not math.isfinite(variance):
        raise ValueError("nonfinite_contextual_ts_reward_variance")
    return float(min(1e4, max(0.25, variance)))


def _new_contextual_ts_policy(*, seed: int) -> dict:
    dimension = len(CONTEXTUAL_TS_FEATURES)
    identity = np.eye(dimension, dtype=np.float64).tolist()
    zero = np.zeros(dimension, dtype=np.float64).tolist()
    return {
        "artifact_schema": CONTEXTUAL_TS_ARTIFACT_SCHEMA,
        "strategy_id": CONTEXTUAL_TS_STRATEGY_ID,
        "strategy_version": CONTEXTUAL_TS_ARTIFACT_SCHEMA,
        "algorithm": "regularized linear Gaussian Thompson sampling",
        "status": "research_only",
        "reason": (
            "Current-revision historical outcomes are not untouched prospective evidence; "
            "the contextual challenger remains research-only."
        ),
        "seed": int(seed),
        "selection_arms": ["home", "away", "abstain"],
        "context": {
            "feature_schema": CONTEXTUAL_TS_FEATURE_SCHEMA,
            "features": CONTEXTUAL_TS_FEATURES,
            "dimension": dimension,
            "scalers": CONTEXTUAL_TS_SCALERS,
            "uses_postgame_context": False,
        },
        "parameters": CONTEXTUAL_TS_PARAMETERS,
        "posterior": {
            side: {
                "precision": deepcopy(identity),
                "natural_mean": zero.copy(),
                "observations": 0,
                "effective_observation_weight": 0.0,
            }
            for side in ("home", "away")
        },
        "training": {},
        "training_risk_uncertainty": {},
        "promotion_gates": {},
    }


def compatible_contextual_ts_policy(policy: dict) -> bool:
    if not isinstance(policy, dict):
        return False
    if (
        policy.get("artifact_schema") != CONTEXTUAL_TS_ARTIFACT_SCHEMA
        or policy.get("strategy_id") != CONTEXTUAL_TS_STRATEGY_ID
        or policy.get("strategy_version") != CONTEXTUAL_TS_ARTIFACT_SCHEMA
        or policy.get("selection_arms") != ["home", "away", "abstain"]
        or policy.get("context") != {
            "feature_schema": CONTEXTUAL_TS_FEATURE_SCHEMA,
            "features": CONTEXTUAL_TS_FEATURES,
            "dimension": len(CONTEXTUAL_TS_FEATURES),
            "scalers": CONTEXTUAL_TS_SCALERS,
            "uses_postgame_context": False,
        }
        or policy.get("parameters") != CONTEXTUAL_TS_PARAMETERS
        or policy.get("status") not in {"research_only", "promoted"}
        or not isinstance(policy.get("training"), dict)
        or not isinstance(policy.get("training_risk_uncertainty"), dict)
        or not isinstance(policy.get("promotion_gates"), dict)
        or any(type(value) is not bool for value in policy.get("promotion_gates", {}).values())
    ):
        return False
    data_hash = policy.get("data_sha256")
    if data_hash is not None and (
        not isinstance(data_hash, str) or len(data_hash) != 64
        or any(character not in "0123456789abcdef" for character in data_hash)
    ):
        return False
    if not isinstance(policy.get("seed"), int) or isinstance(policy.get("seed"), bool):
        return False
    posterior = policy.get("posterior")
    if not isinstance(posterior, dict) or set(posterior) != {"home", "away"}:
        return False
    dimension = len(CONTEXTUAL_TS_FEATURES)
    for arm in ("home", "away"):
        state = posterior[arm]
        if not isinstance(state, dict):
            return False
        try:
            raw_precision = state.get("precision")
            raw_natural_mean = state.get("natural_mean")
            if (
                not isinstance(raw_precision, list)
                or not isinstance(raw_natural_mean, list)
                or any(
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    for row in raw_precision if isinstance(row, list)
                    for value in row
                )
                or any(
                    isinstance(value, bool) or not isinstance(value, (int, float))
                    for value in raw_natural_mean
                )
                or any(not isinstance(row, list) for row in raw_precision)
            ):
                return False
            precision = np.asarray(raw_precision, dtype=np.float64)
            natural_mean = np.asarray(raw_natural_mean, dtype=np.float64)
            observations = state.get("observations")
            raw_weight = state.get("effective_observation_weight")
            if isinstance(raw_weight, bool) or not isinstance(raw_weight, (int, float)):
                return False
            weight = float(raw_weight)
            if (
                precision.shape != (dimension, dimension)
                or natural_mean.shape != (dimension,)
                or not np.isfinite(precision).all()
                or not np.isfinite(natural_mean).all()
                or not math.isfinite(weight) or weight < 0
                or type(observations) is not int or observations < 0
                or weight > observations + 1e-10
                or not np.allclose(precision, precision.T, rtol=0, atol=1e-10)
            ):
                return False
            np.linalg.cholesky(precision)
        except (TypeError, ValueError, np.linalg.LinAlgError):
            return False
    return True


def _posterior_parameters(policy: dict, side: str):
    state = policy["posterior"][side]
    precision = np.asarray(state["precision"], dtype=np.float64)
    eta = np.asarray(state["natural_mean"], dtype=np.float64)
    cholesky = np.linalg.cholesky(precision)
    mean = np.linalg.solve(cholesky.T, np.linalg.solve(cholesky, eta))
    return precision, cholesky, mean


def contextual_ts_scores(
    policy: dict, candidate: dict, *, rng: np.random.Generator | None = None,
) -> dict[str, float]:
    """Sample posterior expected returns; passing no RNG uses posterior means for serving."""
    if not compatible_contextual_ts_policy(policy):
        return {"abstain": 0.0}
    scores = {"abstain": 0.0}
    for side in ("home", "away"):
        features = contextual_features(candidate, side)
        if features is None:
            continue
        _, cholesky, mean = _posterior_parameters(policy, side)
        if rng is None:
            coefficients = mean
        else:
            coefficients = mean + np.linalg.solve(
                cholesky.T,
                rng.standard_normal(len(CONTEXTUAL_TS_FEATURES)),
            )
        score = float(np.asarray(features, dtype=np.float64) @ coefficients)
        if math.isfinite(score):
            scores[side] = score
    return scores


def contextual_ts_action(
    policy: dict, candidate: dict, *, rng: np.random.Generator | None = None,
) -> str:
    scores = contextual_ts_scores(policy, candidate, rng=rng)
    return max(("abstain", "home", "away"), key=lambda arm: scores.get(arm, -math.inf))


def _update_contextual_ts_policy(
    policy: dict, candidate: dict, side: str, outcome: str, *, weight: float = 1.0,
) -> bool:
    features = contextual_features(candidate, side)
    if features is None or outcome not in {"win", "loss", "push"}:
        return False
    odds = (candidate.get("side_prices") or {}).get(side)
    if odds is None and candidate.get("side") == side:
        odds = candidate.get("american_odds")
    reward = american_profit(odds, outcome)
    if reward is None or not math.isfinite(reward) or not 0 < weight <= 1:
        return False
    vector = np.asarray(features, dtype=np.float64)
    variance = _observation_variance(candidate, side)
    state = policy["posterior"][side]
    precision = np.asarray(state["precision"], dtype=np.float64)
    eta = np.asarray(state["natural_mean"], dtype=np.float64)
    precision += (weight / variance) * np.outer(vector, vector)
    eta += (weight / variance) * vector * reward
    if not np.isfinite(precision).all() or not np.isfinite(eta).all():
        raise ValueError("contextual_ts_posterior_overflow")
    state["precision"] = precision.tolist()
    state["natural_mean"] = eta.tolist()
    state["observations"] += 1
    state["effective_observation_weight"] += weight
    return True


def _quote_time(row: dict) -> datetime | None:
    value = row.get("quote_timestamp")
    return value if isinstance(value, datetime) and value.tzinfo is not None else None


def _settlement_time(row: dict) -> datetime | None:
    kickoff = row.get("kickoff")
    if not isinstance(kickoff, datetime) or kickoff.tzinfo is None:
        return None
    return kickoff + COMPLETION_GUARD


def _feedback_weight_by_contest(rows: list[dict]) -> dict[str, float]:
    counts: dict[str, int] = defaultdict(int)
    for row in rows:
        key = str(row.get("canonical_contest_id") or row.get("id") or "")
        if key:
            counts[key] += 1
    return {key: 1.0 / count for key, count in counts.items() if count}


def _apply_settled_feedback(policy: dict, row: dict, weight: float) -> None:
    outcomes = row.get("side_outcomes") or {}
    for side in ("home", "away"):
        outcome = outcomes.get(side)
        if outcome in {"win", "loss", "push"}:
            _update_contextual_ts_policy(policy, row, side, outcome, weight=weight)


def train_contextual_ts(
    rows: Iterable[dict], *, seed: int = 42,
) -> dict:
    """Fit full-information side rewards only when their 24-hour settlement is available."""
    data = [
        dict(row) for row in rows
        if _quote_time(row) is not None and _settlement_time(row) is not None
        and _quote_time(row) < row["kickoff"]
        and isinstance(row.get("side_outcomes"), dict)
    ]
    data.sort(key=lambda row: (_quote_time(row), str(row.get("id", ""))))
    policy = _new_contextual_ts_policy(seed=seed)
    weights = _feedback_weight_by_contest(data)
    pending = []
    sequence = 0
    for row in data:
        quote_at = _quote_time(row)
        while pending and pending[0][0] <= quote_at:
            _, _, settled_row = heapq.heappop(pending)
            key = str(settled_row.get("canonical_contest_id") or settled_row.get("id") or "")
            _apply_settled_feedback(policy, settled_row, weights.get(key, 1.0))
        settled_at = _settlement_time(row)
        heapq.heappush(pending, (settled_at, sequence, row))
        sequence += 1
    while pending:
        _, _, settled_row = heapq.heappop(pending)
        key = str(settled_row.get("canonical_contest_id") or settled_row.get("id") or "")
        _apply_settled_feedback(policy, settled_row, weights.get(key, 1.0))
    uncertainty = contextual_ts_training_uncertainty(policy, data)
    policy["training"] = {
        "opportunities": len(data),
        "contests": len(weights),
        "weeks": len({_week_key(row["kickoff"]) for row in data}),
        "first_quote_cutoff": _quote_time(data[0]).isoformat() if data else None,
        "last_settlement_available": (
            max((_settlement_time(row) for row in data), default=None).isoformat()
            if data else None
        ),
        "feedback": CONTEXTUAL_TS_PARAMETERS["feedback"],
        "update_order": (
            "quote-time decisions; pending labels become available at kickoff+24h; "
            "all books/markets for one contest share one fractional information weight"
        ),
        "source_data_vintage_policy": DATA_VINTAGE_POLICY,
    }
    policy["training_risk_uncertainty"] = uncertainty
    policy["data_sha256"] = sha256(json.dumps(
        [
            (row.get("id"), row.get("canonical_contest_id"),
             _quote_time(row).isoformat(), _settlement_time(row).isoformat(),
             row.get("side_outcomes"), row.get("side_prices"))
            for row in data
        ],
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()
    if not compatible_contextual_ts_policy(policy):
        raise ValueError("trained_contextual_ts_artifact_failed_compatibility")
    return policy


def contextual_ts_training_uncertainty(policy: dict, rows: Iterable[dict]) -> dict:
    standard_deviations = []
    if compatible_contextual_ts_policy(policy):
        for row in rows:
            for side in ("home", "away"):
                features = contextual_features(row, side)
                if features is None:
                    continue
                precision, cholesky, _ = _posterior_parameters(policy, side)
                vector = np.asarray(features, dtype=np.float64)
                solved = np.linalg.solve(cholesky, vector)
                variance = float(solved @ solved)
                if math.isfinite(variance) and variance >= 0:
                    standard_deviations.append(math.sqrt(variance))
    return {
        "contexts": len(standard_deviations),
        "mean_posterior_reward_std": (
            float(np.mean(standard_deviations)) if standard_deviations else None
        ),
        "max_posterior_reward_std": (
            float(max(standard_deviations)) if standard_deviations else None
        ),
        "limit": CONTEXTUAL_TS_TRAINING_RISK_STD_LIMIT,
        "method": "linear posterior coefficient uncertainty; not a betting-risk bound",
    }


def contextual_ts_evaluation_actions(
    rows: Iterable[dict], policy: dict | None, *, seed: int = 42,
) -> dict[str, str]:
    """Simulate Thompson choices with delayed full-information feedback in quote-time order."""
    data = [dict(row) for row in rows if _quote_time(row) is not None]
    data.sort(key=lambda row: (_quote_time(row), str(row.get("id", ""))))
    if policy is None or not compatible_contextual_ts_policy(policy):
        return {str(row.get("id")): "abstain" for row in data}
    online = deepcopy(policy)
    rng = np.random.default_rng(seed)
    weights = _feedback_weight_by_contest(data)
    pending = []
    decisions: dict[str, str] = {}
    sequence = 0
    for row in data:
        quote_at = _quote_time(row)
        while pending and pending[0][0] <= quote_at:
            _, _, settled_row = heapq.heappop(pending)
            key = str(settled_row.get("canonical_contest_id") or settled_row.get("id") or "")
            _apply_settled_feedback(online, settled_row, weights.get(key, 1.0))
        decisions[str(row.get("id"))] = contextual_ts_action(online, row, rng=rng)
        settled_at = _settlement_time(row)
        if settled_at is not None and settled_at > quote_at:
            heapq.heappush(pending, (settled_at, sequence, row))
            sequence += 1
    return decisions


def evaluate_paper_strategies(
    rows: Iterable[dict], policy: dict, residuals: Iterable[float], *,
    contextual_policy: dict | None = None,
    seed: int = 42, scenarios: int = 2000,
) -> dict:
    """Compare selectors under a shared paper allocator, retaining legacy Q sizing."""
    rows = [dict(row) for row in rows]
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if isinstance(row.get("kickoff"), datetime) and row.get("outcome") in {"win", "loss", "push"}:
            grouped[_week_key(row["kickoff"])].append(dict(row))
    names = (
        "abstain", "current_benchmark", "ev_allocator", "q_learning_matched",
        CONTEXTUAL_TS_STRATEGY_ID, "q_learning",
    )
    ts_actions = contextual_ts_evaluation_actions(rows, contextual_policy, seed=seed)
    returns = {name: defaultdict(float) for name in names}
    estimated_risk = defaultdict(list)
    stake_counts = defaultdict(int)
    for week, week_rows in grouped.items():
        for name in names:
            returns[name][week] = 0.0
        week_rows.sort(key=lambda r: (r["kickoff"], str(r.get("id", ""))))
        selected = {name: [] for name in names}
        exposure = 0
        for index, row in enumerate(week_rows):
            candidate = {**row, "stake_units": MAX_STAKE_UNITS}
            ml = row.get("market") == "moneyline"
            baseline_pick = row.get("market_favorite") if ml else row.get("baseline_pick")
            if isinstance(baseline_pick, str):
                baseline_pick = baseline_pick.split("@", 1)[0]
            actual_margin = float(row.get("actual_margin", 0))
            baseline_price = (
                row.get("market_favorite_odds") if ml else row.get("baseline_odds")
            )
            baseline_selected = (
                baseline_pick in {"home", "away"}
                and _finite(baseline_price) is not None
                and _finite(baseline_price) == int(_finite(baseline_price))
                and abs(_finite(baseline_price)) >= 100
            )
            ev_selected = baseline_ev_action(row) == "bet"
            q_units = q_learning_action(
                policy, row, exposed=exposure, remaining=len(week_rows) - index,
            )
            if baseline_selected:
                baseline = _candidate_for_side(row, baseline_pick, actual_margin)
                baseline["american_odds"] = baseline_price
                baseline["outcome"] = _row_outcome(
                    actual_margin, {**baseline, "american_odds": baseline_price},
                )
                selected["current_benchmark"].append({
                    **baseline, "stake_units": MAX_STAKE_UNITS,
                })
            if ev_selected:
                selected["ev_allocator"].append({
                    **candidate, "outcome": _row_outcome(actual_margin, candidate),
                })
            if q_units:
                selected["q_learning_matched"].append({
                    **candidate, "stake_units": MAX_STAKE_UNITS,
                    "outcome": _row_outcome(actual_margin, candidate),
                })
                selected["q_learning"].append({
                    **candidate, "stake_units": q_units, "outcome": _row_outcome(actual_margin, candidate),
                })
                exposure += q_units
            ts_side = ts_actions.get(str(row.get("id")), "abstain")
            if ts_side in {"home", "away"}:
                ts_candidate = _candidate_for_side(row, ts_side, actual_margin)
                selected[CONTEXTUAL_TS_STRATEGY_ID].append({
                    **ts_candidate, "stake_units": MAX_STAKE_UNITS,
                    "outcome": _row_outcome(actual_margin, ts_candidate),
                })
        for name in names[1:]:
            gate = gate_new_bets(
                [{**r, "policy_action": "bet"} for r in selected[name]], [],
                residuals, scenarios=scenarios, seed=seed,
            )
            estimated_risk[name].append(gate["estimated_portfolio_risk"]["cvar_loss"])
            selected[name] = gate["accepted"]
        for name in names:
            for row in selected[name]:
                pnl = american_profit(row.get("american_odds"), row["outcome"], row["stake_units"])
                if pnl is None:
                    continue
                returns[name][week] += pnl
                stake_counts[name] += row["stake_units"]
    strategy_metrics = {}
    for name in names:
        weekly = dict(returns[name])
        values = list(weekly.values())
        total = sum(values)
        running, peak, max_drawdown = 0.0, 0.0, 0.0
        for value in values:
            running += value
            peak = max(peak, running)
            max_drawdown = max(max_drawdown, peak - running)
        strategy_metrics[name] = {
            "weeks": len(grouped), "stake_units": stake_counts[name],
            "net_profit": total, "mean_weekly_profit": total / max(1, len(grouped)),
            "max_drawdown": max_drawdown,
            "observed_weekly_loss_exceedances": sum(value < -WEEKLY_CVAR_LIMIT for value in values),
            "observed_weekly_loss_exceedance_rate": (
                sum(value < -WEEKLY_CVAR_LIMIT for value in values) / len(values) if values else None
            ),
            "observed_weekly_loss_max": max((max(0.0, -value) for value in values), default=0.0),
            "observed_weekly_cvar95_loss": (
                estimate_cvar95(values)["cvar_loss"] if values else None
            ),
            "max_estimated_weekly_cvar95_loss": max(estimated_risk[name], default=0.0),
            "modeled_weekly_cvar95_loss": max(estimated_risk[name], default=0.0),
            "week_block_uncertainty": week_block_bootstrap(weekly, seed=seed),
            "stake_allocator": (
                "legacy q-learning multi-unit policy" if name == "q_learning"
                else "shared $100 bankroll, 1-5 unit allocator, and $30 estimated weekly CVaR95 gate"
            ),
            "selector": {
                "q_learning_matched": "legacy Q policy selects bet/abstain; common allocator sets units",
                CONTEXTUAL_TS_STRATEGY_ID: (
                    "linear contextual Thompson sampling selects home/away/abstain; "
                    "common allocator sets units"
                ),
                "q_learning": "legacy Q policy selects both bet/abstain and unit count",
                "ev_allocator": "positive expected value selector; common allocator sets units",
                "current_benchmark": "market favorite / home spread selector; common allocator sets units",
                "abstain": "no bet",
            }[name],
            "full_information_outcome_assisted": name == CONTEXTUAL_TS_STRATEGY_ID,
            "not_a_profitability_claim": True,
        }
    return {
        "evaluation_policy": DATA_VINTAGE_POLICY,
        "data_vintage_policy": DATA_VINTAGE_POLICY,
        "weeks": len(grouped), "evaluation_rows": sum(len(v) for v in grouped.values()),
        "evaluation_contests": len({
            str(row.get("canonical_contest_id") or row.get("id"))
            for value in grouped.values() for row in value
        }),
        "strategies": strategy_metrics,
        "training_promoted": policy.get("status") == "promoted",
        "contextual_ts_policy_available": compatible_contextual_ts_policy(
            contextual_policy or {}
        ),
        "quote_opportunities_share_contest_outcomes": True,
        "notice": (
            "Heldout paper comparison; all selectors share quote opportunities, joint contest outcomes, "
            "and the same independent bankroll/CVaR allocator. The separate legacy Q strategy retains "
            "its learned unit sizing. Contextual TS uses full-information outcomes after delayed settlement; "
            "this is not logged-bandit IPS/OPE evidence."
        ),
    }


def _candidate_for_side(row: dict, side: str, actual_margin: float) -> dict:
    prices = row.get("side_prices") or {}
    probabilities_by_side = row.get("side_probabilities") or {}
    price = prices.get(side, row.get("american_odds") if row.get("side") == side else None)
    probability = probabilities_by_side.get(
        side, row.get("p_win") if row.get("side") == side else None,
    )
    push = row.get("p_push", 0.0) if row.get("market") == "spread" else 0.0
    result = {
        **row, "side": side, "american_odds": price, "p_win": probability,
        "p_push": push,
        "expected_value": expected_value(
            {"american_odds": price, "p_push": push}, probability,
        ) if probability is not None else None,
        "outcome": _row_outcome(actual_margin, {**row, "side": side}),
    }
    if result["expected_value"] is not None and math.isfinite(result["expected_value"]):
        result["expected_value"] = float(result["expected_value"])
    else:
        result["expected_value"] = 0.0
    return result


def promotion_decision(calibrator: dict, evaluation: dict) -> dict:
    rl = evaluation.get("strategies", {}).get("q_learning", {})
    ev = evaluation.get("strategies", {}).get("ev_allocator", {})
    gates = {
        "calibration_passed": calibrator.get("status") == "promoted",
        "at_least_200_heldout_rows": evaluation.get("evaluation_rows", 0) >= 200,
        "at_least_200_heldout_contests": evaluation.get("evaluation_contests", 0) >= 200,
        "at_least_12_heldout_weeks": evaluation.get("weeks", 0) >= 12,
        "positive_rl_net_profit": rl.get("net_profit", 0) > 0,
        "rl_beats_ev_allocator": rl.get("net_profit", 0) > ev.get("net_profit", 0),
        "positive_week_block_lower_bound": (
            (rl.get("week_block_uncertainty") or {}).get("lower_95") is not None
            and rl["week_block_uncertainty"]["lower_95"] > 0
        ),
        "estimated_weekly_cvar_within_budget": (
            rl.get("max_estimated_weekly_cvar95_loss", math.inf) <= WEEKLY_CVAR_LIMIT
        ),
    }
    return {
        "status": "promoted" if all(gates.values()) else "research_only",
        "gates": gates,
        "reason": (
            "All preregistered calibration, heldout, benchmark, uncertainty, and risk gates passed."
            if all(gates.values()) else
            "Research-only: one or more preregistered model or policy promotion gates failed."
        ),
    }


def contextual_ts_promotion_decision(
    calibrator: dict, evaluation: dict, policy: dict,
) -> dict:
    ts = evaluation.get("strategies", {}).get(CONTEXTUAL_TS_STRATEGY_ID, {})
    q_matched = evaluation.get("strategies", {}).get("q_learning_matched", {})
    ev = evaluation.get("strategies", {}).get("ev_allocator", {})
    uncertainty = policy.get("training_risk_uncertainty") or {}
    heldout_contests = evaluation.get("evaluation_contests", 0)
    heldout_rows = evaluation.get("evaluation_rows", 0)
    gates = {
        "calibration_passed": calibrator.get("status") == "promoted",
        "at_least_200_heldout_opportunities": heldout_rows >= 200,
        "at_least_200_heldout_contests": heldout_contests >= 200,
        "at_least_12_heldout_weeks": evaluation.get("weeks", 0) >= 12,
        "positive_contextual_ts_net_profit": ts.get("net_profit", 0) > 0,
        "contextual_ts_beats_q_learning_matched": (
            ts.get("net_profit", 0) > q_matched.get("net_profit", 0)
        ),
        "contextual_ts_beats_ev_allocator": ts.get("net_profit", 0) > ev.get("net_profit", 0),
        "positive_week_block_lower_bound": (
            (ts.get("week_block_uncertainty") or {}).get("lower_95") is not None
            and ts["week_block_uncertainty"]["lower_95"] > 0
        ),
        "observed_weekly_cvar_within_budget": (
            ts.get("observed_weekly_cvar95_loss", math.inf) <= WEEKLY_CVAR_LIMIT
        ),
        "modeled_weekly_cvar_within_budget": (
            ts.get("modeled_weekly_cvar95_loss", math.inf) <= WEEKLY_CVAR_LIMIT
        ),
        "training_risk_uncertainty_within_limit": (
            uncertainty.get("max_posterior_reward_std") is not None
            and uncertainty["max_posterior_reward_std"] <= CONTEXTUAL_TS_TRAINING_RISK_STD_LIMIT
        ),
        "untouched_temporal_test_data_available": (
            evaluation.get("data_vintage_policy") == "untouched_temporal_holdout"
        ),
    }
    return {
        "status": "promoted" if all(gates.values()) else "research_only",
        "gates": gates,
        "reason": (
            "All preregistered contextual-bandit, matched-allocator, sample, uncertainty, and risk gates passed."
            if all(gates.values()) else
            "Research-only: the challenger lacks untouched prospective evidence and/or failed a "
            "calibration, sample, matched-selector, uncertainty, or risk gate."
        ),
        "benchmark_semantics": {
            "q_learning_matched": "Q-learning selects bet/abstain; the shared independent allocator sets units.",
            "q_learning_legacy": "Legacy Q-learning retains its learned unit-size action for reference only.",
            "contextual_ts": "Thompson sampling selects home/away/abstain; the shared independent allocator sets units.",
            "ev_allocator": "Positive-EV selector under the same independent allocator.",
        },
    }


def _outcome_from_margin(margin: float, side: str, market: str, line: float | None) -> str:
    if market == "moneyline":
        if margin == 0:
            return "push"
        won = margin > 0 if side == "home" else margin < 0
    else:
        if line is None:
            return "unavailable"
        adjusted = margin + line
        if adjusted == 0:
            return "push"
        won = adjusted > 0 if side == "home" else adjusted < 0
    return "win" if won else "loss"


def _candidate_opportunities(rows: list[dict], residuals: Iterable[float]) -> list[dict]:
    errors = np.asarray(list(residuals), dtype=np.float64)
    if not len(errors):
        return []
    opportunities = []
    for row in rows:
        mean, actual = float(row["forecast_margin"]), float(row["actual_margin"])
        p_home_win, _ = _probability(errors, mean, 0)
        p_home_cover = p_push = None
        line = _finite(row.get("home_spread"))
        if line is not None:
            p_home_cover, p_push = _probability(errors, mean, line)
        for market, probabilities_by_side, prices in (
            ("moneyline", {"home": p_home_win, "away": 1 - p_home_win},
             {"home": row.get("home_h2h_price"), "away": row.get("away_h2h_price")}),
            ("spread", (
                {"home": p_home_cover, "away": max(0.0, 1 - p_home_cover - p_push)}
                if p_home_cover is not None else {}
            ), {"home": row.get("home_spread_price"), "away": row.get("away_spread_price")}),
        ):
            scored = []
            for side, probability in probabilities_by_side.items():
                ev = expected_value(
                    {"american_odds": prices[side], "p_push": p_push if market == "spread" else 0},
                    probability,
                )
                if ev is not None:
                    scored.append((ev, side, prices[side], probability))
            if not scored:
                continue
            ev, side, odds, p_win = max(scored)
            favorite_probability = implied_probability(
                row.get("home_h2h_price"), row.get("away_h2h_price")
            )
            market_favorite = (
                "home" if favorite_probability is not None and favorite_probability > 0.5
                else "away" if favorite_probability is not None and favorite_probability < 0.5
                else None
            )
            market_favorite_odds = (
                row.get("home_h2h_price") if market_favorite == "home"
                else row.get("away_h2h_price") if market_favorite == "away" else None
            )
            baseline_pick = "home" if market == "spread" and line is not None else market_favorite
            baseline_odds = (
                row.get("home_spread_price") if market == "spread" else market_favorite_odds
            )
            side_prices = {
                side: int(_finite(price))
                for side, price in prices.items()
                if _finite(price) is not None
                and _finite(price) == int(_finite(price))
                and abs(_finite(price)) >= 100
            }
            side_probabilities = {
                side: float(probability)
                for side, probability in probabilities_by_side.items()
                if side in side_prices and _finite(probability) is not None
            }
            side_expected_values = {
                side: expected_value(
                    {
                        "american_odds": side_prices[side],
                        "p_push": p_push if market == "spread" else 0.0,
                    },
                    probability,
                )
                for side, probability in side_probabilities.items()
            }
            side_outcomes = {
                side: _outcome_from_margin(actual, side, market, line)
                for side in side_prices
            }
            quote_identity = (
                f'{row.get("canonical_contest_id")}:{market}:'
                f'{row.get("bookmaker_key") or "unknown"}:{row.get("snapshot_id") or "unknown"}'
            )
            opportunities.append({
                **row, "id": quote_identity,
                "market": market, "side": side, "american_odds": odds,
                "p_win": p_win, "p_push": p_push if market == "spread" else 0.0,
                "expected_value": ev,
                "outcome": side_outcomes[side],
                "side_prices": side_prices,
                "side_probabilities": side_probabilities,
                "side_expected_values": side_expected_values,
                "side_outcomes": side_outcomes,
                "market_favorite": market_favorite,
                "market_favorite_odds": market_favorite_odds,
                "baseline_pick": baseline_pick, "baseline_odds": baseline_odds,
                "home_spread": line,
            })
    return opportunities


def build_training_result(
    forecasts: Iterable[dict], quotes: Iterable[dict], *,
    seed: int = 42, episodes: int = 3000,
) -> dict:
    """Build a reproducible research artifact from unique walk-forward forecasts and quotes."""
    forecast_by_id = {
        str(row.get("canonical_contest_id") or row.get("game_id")): dict(row)
        for row in forecasts
        if row.get("canonical_contest_id") or row.get("game_id")
    }
    quotes_by_id: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for quote in quotes:
        key = str(quote.get("canonical_contest_id") or "")
        kickoff, quoted_at, source_kickoff = (
            quote.get("commence_time"), quote.get("snapshot_timestamp"),
            quote.get("quote_source_kickoff"),
        )
        if (
            key in forecast_by_id and isinstance(kickoff, datetime)
            and isinstance(quoted_at, datetime) and isinstance(source_kickoff, datetime)
            and quoted_at < kickoff and quoted_at < source_kickoff
            and quote.get("bookmaker_key")
        ):
            quotes_by_id[(key, str(quote["bookmaker_key"]))].append(dict(quote))
    data = []
    for (key, _bookmaker), candidates in quotes_by_id.items():
        forecast = forecast_by_id.get(key)
        if not forecast:
            continue
        quote = max(
            candidates,
            key=lambda row: (
                row["snapshot_timestamp"], row.get("snapshot_id", 0),
            ),
        )
        data.append({
            **forecast,
            "home_spread": quote.get("home_spread"),
            "home_spread_price": quote.get("home_spread_price"),
            "away_spread": quote.get("away_spread"),
            "away_spread_price": quote.get("away_spread_price"),
            "home_h2h_price": quote.get("home_h2h_price"),
            "away_h2h_price": quote.get("away_h2h_price"),
            "quote_timestamp": quote["snapshot_timestamp"],
            "quote_source_kickoff": quote.get("quote_source_kickoff"),
            "bookmaker_key": quote.get("bookmaker_key"),
            "snapshot_id": quote.get("snapshot_id"),
        })
    data.sort(key=lambda row: (
        row["kickoff"], str(row.get("canonical_contest_id") or row.get("game_id")),
        str(row.get("bookmaker_key") or ""), row["quote_timestamp"],
    ))
    contest_rows: dict[str, dict] = {}
    for row in data:
        key = str(row.get("canonical_contest_id") or row.get("game_id"))
        prior = contest_rows.get(key)
        if prior is None or (
            row["quote_timestamp"], str(row.get("bookmaker_key") or "")
        ) > (prior["quote_timestamp"], str(prior.get("bookmaker_key") or "")):
            contest_rows[key] = row
    unique_contests = sorted(
        contest_rows.values(), key=lambda row: (row["kickoff"], str(row.get("game_id", ""))),
    )
    if len(unique_contests) < MIN_CALIBRATION_GAMES + MIN_HELDOUT_GAMES:
        ts_policy = _new_contextual_ts_policy(seed=seed)
        return {
            "model_version": MODEL_VERSION, "status": "blocked",
            "reason": "Not enough unique walk-forward forecasts with eligible pregame quotes.",
            "training_games": len(unique_contests), "data_vintage_policy": DATA_VINTAGE_POLICY,
            "strategy_artifacts": {CONTEXTUAL_TS_STRATEGY_ID: ts_policy},
            "contextual_ts_policy": ts_policy,
            "contextual_ts_promotion": {
                "status": "research_only",
                "reason": "Insufficient unique contest data; no promotion.",
                "gates": {"untouched_temporal_test_data_available": False},
            },
            "calibrator": fit_margin_calibrator(unique_contests, seed=seed),
            "q_policy": {"status": "blocked", "reason": "No trainable calibration cohort."},
            "evaluation": {
                "weeks": 0, "evaluation_rows": 0, "evaluation_contests": 0,
                "strategies": {}, "data_vintage_policy": DATA_VINTAGE_POLICY,
            },
        }
    split = len(unique_contests) * 7 // 10
    train_contests = unique_contests[:split]
    heldout_contests = unique_contests[split:]
    train_ids = {
        str(row.get("canonical_contest_id") or row.get("game_id")) for row in train_contests
    }
    heldout_ids = {
        str(row.get("canonical_contest_id") or row.get("game_id")) for row in heldout_contests
    }
    train_rows = [
        row for row in data
        if str(row.get("canonical_contest_id") or row.get("game_id")) in train_ids
    ]
    heldout_rows = [
        row for row in data
        if str(row.get("canonical_contest_id") or row.get("game_id")) in heldout_ids
    ]
    training_calibrator = fit_margin_calibrator(
        train_contests, min_calibration_games=50, min_heldout_games=25, seed=seed,
    )
    training_residuals = training_calibrator.get("calibration_residuals", [])
    if not training_residuals:
        ts_policy = _new_contextual_ts_policy(seed=seed)
        return {
            "model_version": MODEL_VERSION, "status": "blocked",
            "reason": "Chronological training calibration cohort is unavailable.",
            "training_games": len(unique_contests), "data_vintage_policy": DATA_VINTAGE_POLICY,
            "strategy_artifacts": {CONTEXTUAL_TS_STRATEGY_ID: ts_policy},
            "contextual_ts_policy": ts_policy,
            "contextual_ts_promotion": {
                "status": "research_only",
                "reason": "Training calibration cohort unavailable; no promotion.",
                "gates": {"untouched_temporal_test_data_available": False},
            },
            "calibrator": fit_margin_calibrator(unique_contests, seed=seed),
            "q_policy": {"status": "blocked", "reason": "Calibration cohort unavailable."},
            "evaluation": {
                "weeks": 0, "evaluation_rows": 0, "evaluation_contests": 0,
                "strategies": {}, "data_vintage_policy": DATA_VINTAGE_POLICY,
            },
        }
    policy_contest_cutoff = len(train_contests) * 7 // 10
    policy_train_ids = {
        str(row.get("canonical_contest_id") or row.get("game_id"))
        for row in train_contests[policy_contest_cutoff:]
    }
    policy_train_rows = [
        row for row in train_rows
        if str(row.get("canonical_contest_id") or row.get("game_id")) in policy_train_ids
    ]
    train_opportunities = _candidate_opportunities(policy_train_rows, training_residuals)
    policy = train_q_learning(train_opportunities, episodes=episodes, seed=seed)
    contextual_policy = train_contextual_ts(train_opportunities, seed=seed)
    heldout_opportunities = _candidate_opportunities(heldout_rows, training_residuals)
    evaluation = evaluate_paper_strategies(
        heldout_opportunities, policy, training_residuals,
        contextual_policy=contextual_policy, seed=seed,
    )
    evaluation["data_vintage_policy"] = DATA_VINTAGE_POLICY
    evaluation["untouched_temporal_test_data_available"] = False
    evaluation["split_unit"] = "canonical_contest_id"
    evaluation["training_opportunity_rows"] = len(train_opportunities)
    calibrator = fit_margin_calibrator(unique_contests, seed=seed)
    decision = promotion_decision(calibrator, evaluation)
    contextual_decision = contextual_ts_promotion_decision(
        calibrator, evaluation, contextual_policy,
    )
    contextual_policy.update({
        "status": contextual_decision["status"],
        "reason": contextual_decision["reason"],
        "promotion_gates": contextual_decision["gates"],
        "benchmark_semantics": contextual_decision["benchmark_semantics"],
        "evaluation": evaluation["strategies"].get(CONTEXTUAL_TS_STRATEGY_ID, {}),
    })
    data_hash = sha256(json.dumps(
        [(row.get("game_id"), row.get("canonical_contest_id"), row.get("bookmaker_key"),
          row.get("snapshot_id"), row["kickoff"].isoformat(),
          row["quote_timestamp"].isoformat(), row["forecast_margin"], row["actual_margin"],
          row.get("home_spread"), row.get("home_h2h_price"), row.get("away_h2h_price"))
         for row in data], sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()
    return {
        "model_version": MODEL_VERSION, "status": decision["status"],
        "reason": decision["reason"], "promotion_gates": decision["gates"],
        "data_vintage_policy": DATA_VINTAGE_POLICY, "data_sha256": data_hash,
        "walk_forward_forecasts": len(unique_contests),
        "quote_opportunities": len(data),
        "training_rows": len(train_contests), "training_contests": len(train_contests),
        "training_quote_opportunities": len(train_rows),
        "heldout_rows": len(heldout_contests), "heldout_contests": len(heldout_contests),
        "heldout_quote_opportunities": len(heldout_rows),
        "seed": seed,
        "algorithm": (
            "margin-only Ridge mean, empirical residual calibration, legacy tabular Q-learning, "
            "and linear contextual Gaussian Thompson sampling challenger"
        ),
        "training_calibrator": training_calibrator,
        "calibrator": calibrator,
        "q_policy": policy,
        "contextual_ts_policy": contextual_policy,
        "strategy_artifacts": {CONTEXTUAL_TS_STRATEGY_ID: contextual_policy},
        "contextual_ts_promotion": contextual_decision,
        "evaluation": evaluation,
        "notice": (
            "The contextual challenger is research-only because this current-revision backtest "
            "does not provide an untouched prospective holdout. Q-learning retains its legacy "
            "promotion decision. No paper result establishes future profit."
        ),
    }
