"""Immutable pregame projection capture and historical quote replay."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import logging
import math
import uuid

from market_intelligence.gameday import (
    MIN_TRAIN_GAMES,
    MIN_HELDOUT_GAMES,
    RIDGE_LAMBDA,
    _evaluation,
    _fit,
    _predict,
    _valid_games,
    american_decimal,
)

logger = logging.getLogger(__name__)
UTC = timezone.utc
MODEL_VERSION = "ridge-opponent-adjusted-v1"
MODEL_CONFIG = {
    "ridge_lambda": RIDGE_LAMBDA,
    "minimum_train_games": MIN_TRAIN_GAMES,
    "minimum_heldout_games": MIN_HELDOUT_GAMES,
    "team_minimum": 5,
}
MODEL_CONFIG_HASH = hashlib.sha256(
    json.dumps(MODEL_CONFIG, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
HYBRID_REPLAY_MODE = "recorded_then_reconstructed"
RECORDED_ONLY_MODE = "recorded_projections_only"
POINT_IN_TIME_POLICY = "point_in_time_score_updates"
CURRENT_REVISION_POLICY = "current_revision_backtest"
RECONSTRUCTION_COMPLETION_GUARD = timedelta(hours=24)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _stable_hash(value: object) -> str:
    body = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(body.encode()).hexdigest()


def build_projection(
    raw: dict,
    *,
    as_of: datetime,
    phase: str,
    data_vintage_policy: str = POINT_IN_TIME_POLICY,
    model_cache: dict | None = None,
) -> dict:
    """Build a reproducible forecast using the selected score-vintage policy."""
    game = raw["game"]
    kickoff = game["commence_time"]
    safe_as_of = min(as_of, kickoff)
    if data_vintage_policy == POINT_IN_TIME_POLICY:
        visible_history = [
            item for item in raw.get("history", [])
            if item.get("score_last_update") is None
            or (
                isinstance(item.get("score_last_update"), datetime)
                and item["score_last_update"].tzinfo is not None
                and item["score_last_update"] <= safe_as_of
            )
        ]
    elif data_vintage_policy == CURRENT_REVISION_POLICY:
        visible_history = [
            item for item in raw.get("history", [])
            if isinstance(item.get("commence_time"), datetime)
            and item["commence_time"] + RECONSTRUCTION_COMPLETION_GUARD <= safe_as_of
        ]
    else:
        raise ValueError(f"unsupported_data_vintage_policy:{data_vintage_policy}")
    history = _valid_games(visible_history, safe_as_of)
    if data_vintage_policy == CURRENT_REVISION_POLICY:
        history = history[-5000:]
    training = [item for item in history if item["commence_time"] < kickoff]
    counts: dict[str, int] = {}
    for item in training:
        for team in (item["home_team"], item["away_team"]):
            counts[team] = counts.get(team, 0) + 1
    training_rows = [
        {
            "game_id": item["game_id"],
            "commence_time": _iso(item["commence_time"]),
            "home_team": item["home_team"],
            "away_team": item["away_team"],
            "home_score": item["home_score"],
            "away_score": item["away_score"],
            "score_last_update": _iso(item.get("score_last_update")),
            "canonical_contest_id": item.get("canonical_contest_id"),
            "source_score_game_id": item.get("source_score_game_id"),
            "source_game_ids": item.get("source_game_ids"),
            "source_provenance": item.get("source_provenance"),
            "mapping_status": item.get("mapping_status"),
            "score_source_kickoff": _iso(item.get("score_source_kickoff")),
        }
        for item in training
    ]
    data_hash = _stable_hash(training_rows)
    cache = model_cache if model_cache is not None else {}
    training_rows = cache.setdefault(("training_snapshot", data_hash), training_rows)
    evaluation_key = ("evaluation", data_hash)
    if evaluation_key not in cache:
        cache[evaluation_key] = _evaluation(history)
    evaluation = cache[evaluation_key]
    forecast = None
    status = "insufficient_data"
    reason = evaluation.get("reason") or "Insufficient historical games or team coverage."
    if (
        len(training) >= MIN_TRAIN_GAMES
        and evaluation.get("available") is True
        and counts.get(game["home_team"], 0) >= 5
        and counts.get(game["away_team"], 0) >= 5
    ):
        teams = sorted({team for item in training for team in (item["home_team"], item["away_team"])})
        teams_key = tuple(teams)
        fit_key = ("fit", data_hash, teams_key)
        if fit_key not in cache:
            cache[fit_key] = _fit(training, teams)
        coefficients = cache[fit_key]
        prediction_key = ("prediction", data_hash, teams_key, game["home_team"], game["away_team"])
        if prediction_key not in cache:
            cache[prediction_key] = _predict(game, teams, coefficients) if coefficients else None
        values = cache[prediction_key]
        if values is not None:
            home, away = max(0.0, values[0]), max(0.0, values[1])
            if not all(math.isfinite(value) for value in (home, away, home - away, home + away)):
                raise ValueError("nonfinite_model_output")
            forecast = {
                "home_points": home,
                "away_points": away,
                "home_margin": home - away,
                "total_points": home + away,
            }
            status, reason = "succeeded", None
    return {
        "game_id": game["game_id"],
        "scheduled_kickoff": kickoff,
        "phase": phase,
        "as_of": as_of,
        "model_version": MODEL_VERSION,
        "model_config_hash": MODEL_CONFIG_HASH,
        "training_data_hash": data_hash,
        "training_data_snapshot": training_rows,
        "training_games": len(training),
        "data_vintage_policy": data_vintage_policy,
        "status": status,
        "status_reason": reason,
        "forecast": forecast,
    }


def valid_american(odds: object) -> Decimal | None:
    if isinstance(odds, bool) or odds is None:
        return None
    try:
        value = Decimal(str(odds))
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite() or value != value.to_integral_value() or abs(value) < 100:
        return None
    return value


def net_profit(odds: object, outcome: str) -> Decimal | None:
    price = valid_american(odds)
    if outcome not in {"win", "loss", "push"}:
        return None
    if price is None:
        return None
    if outcome == "loss":
        return Decimal("-1")
    if outcome == "push":
        return Decimal("0")
    return price / Decimal(100) if price > 0 else Decimal(100) / abs(price)


def settle_moneyline(pick: str | None, home_score: object, away_score: object) -> str | None:
    if pick not in {"home", "away"} or home_score is None or away_score is None:
        return None
    home, away = _number(home_score), _number(away_score)
    if home is None or away is None or home == away:
        return None
    return "win" if (home > away) == (pick == "home") else "loss"


def settle_spread(home_score: object, away_score: object, home_spread: object) -> str | None:
    values = []
    for value in (home_score, away_score, home_spread):
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError):
            return None
        if not number.is_finite():
            return None
        values.append(number)
    home, away, line = values
    if home < 0 or away < 0:
        return None
    adjusted = home + line
    if adjusted == away:
        return "push"
    return "win" if adjusted > away else "loss"


def model_picks(forecast: dict | None, quote: dict) -> dict:
    picks = {"moneyline_pick": None, "moneyline_odds": None, "spread_pick": None, "spread_odds": None}
    if not forecast:
        return picks
    margin = _number(forecast.get("home_margin"))
    if margin is not None and margin != 0:
        side = "home" if margin > 0 else "away"
        odds = quote.get(f"{side}_h2h_price")
        if valid_american(odds) is not None:
            picks["moneyline_pick"], picks["moneyline_odds"] = side, odds
    home_line = _number(quote.get("home_spread"))
    away_line = _number(quote.get("away_spread"))
    if (
        margin is not None and home_line is not None and away_line == -home_line
        and margin + home_line != 0
    ):
        side = "home" if margin + home_line > 0 else "away"
        odds = quote.get(f"{side}_spread_price")
        if valid_american(odds) is not None:
            picks["spread_pick"], picks["spread_odds"] = side, odds
    return picks


def market_favorite(quote: dict) -> tuple[str | None, object | None]:
    home, away = quote.get("home_h2h_price"), quote.get("away_h2h_price")
    home_decimal, away_decimal = american_decimal(home), american_decimal(away)
    if home_decimal is None or away_decimal is None:
        return None, None
    home_probability, away_probability = 1 / home_decimal, 1 / away_decimal
    if home_probability == away_probability:
        return None, None
    return ("home", home) if home_probability > away_probability else ("away", away)


def _quote_metric(quote: dict, field: str) -> float | None:
    return _number(quote.get(field))


def _ledger_row(run_id: str, game: dict, quote: dict, projection: dict | None) -> dict:
    kickoff = game["commence_time"]
    observed = quote["snapshot_timestamp"]
    forecast = projection.get("forecast") if projection and projection.get("status") == "succeeded" else None
    picks = model_picks(forecast, quote)
    favorite, favorite_odds = market_favorite(quote)
    home_line = _quote_metric(quote, "home_spread")
    spread_base_pick = "home" if home_line is not None and valid_american(quote.get("home_spread_price")) is not None else None
    rows = []
    for market in ("moneyline", "spread"):
        if market == "moneyline":
            model_pick, model_odds = picks["moneyline_pick"], picks["moneyline_odds"]
            baseline_pick, baseline_odds = favorite, favorite_odds
            home_price, away_price = quote.get("home_h2h_price"), quote.get("away_h2h_price")
        else:
            model_pick, model_odds = picks["spread_pick"], picks["spread_odds"]
            baseline_pick = spread_base_pick
            baseline_odds = quote.get("home_spread_price") if baseline_pick else None
            home_price, away_price = quote.get("home_spread_price"), quote.get("away_spread_price")
        rows.append({
            "run_id": run_id,
            "game_id": game["game_id"],
            "snapshot_id": quote["snapshot_id"],
            "bookmaker_key": quote["bookmaker_key"],
            "market_type": market,
            "quote_timestamp": observed,
            "scheduled_kickoff": kickoff,
            "projection_id": projection.get("projection_id") if projection else None,
            "projection_generated_at": projection.get("generated_at") if projection else None,
            "projection_as_of": projection.get("as_of") if projection else None,
            "model_version": projection.get("model_version") if projection else None,
            "model_config_hash": projection.get("model_config_hash") if projection else None,
            "training_data_hash": projection.get("training_data_hash") if projection else None,
            "training_data_snapshot": projection.get("training_data_snapshot", []) if projection else [],
            "training_games": projection.get("training_games", 0) if projection else 0,
            "forecast_origin": projection.get("origin", "unavailable") if projection else "unavailable",
            "forecast_status_reason": projection.get("status_reason") if projection else
                "No eligible recorded forecast or reconstruction was available.",
            "reconstructed_at": projection.get("reconstructed_at") if projection else None,
            "source_cutoff": observed,
            "data_vintage_policy": projection.get("data_vintage_policy", "recorded_capture_snapshot")
                if projection else "unavailable",
            "model_forecast": forecast,
            "home_spread": _number(quote.get("home_spread")),
            "away_spread": _number(quote.get("away_spread")),
            "home_h2h_price": quote.get("home_h2h_price"),
            "away_h2h_price": quote.get("away_h2h_price"),
            "home_spread_price": quote.get("home_spread_price"),
            "away_spread_price": quote.get("away_spread_price"),
            "model_pick": model_pick if market == "moneyline" else (
                f"{model_pick}@home_spread" if model_pick == "home" else
                f"{model_pick}@away_spread" if model_pick == "away" else None
            ),
            "model_odds": model_odds,
            "baseline_pick": baseline_pick if market == "moneyline" else (
                "home@home_spread" if baseline_pick else None
            ),
            "baseline_odds": baseline_odds,
            "model_status": "no_wager" if model_pick is None else "pending",
            "baseline_status": "no_wager" if baseline_pick is None else "pending",
            "actual_home_score": game.get("home_score"),
            "actual_away_score": game.get("away_score"),
            "actual_completed": game.get("completed") is True,
            "settlement_note": game.get("score_status", "Uses the currently stored final-score revision."),
            **{key: quote.get(key) for key in (
                "canonical_contest_id", "source_game_id", "quote_source_kickoff",
                "source_score_game_id", "score_source_kickoff", "source_provenance",
                "mapping_status", "score_status",
            )},
            "market_implied_margin": (
                -home_line if market == "spread" and home_line is not None else None
            ),
        })
    return {"rows": rows, "projection": projection}


def latest_eligible_projection(
    projections: list[dict], *, quote_timestamp: datetime, scheduled_kickoff: datetime
) -> dict | None:
    eligible = [
        projection for projection in projections
        if projection.get("status") == "succeeded"
        and isinstance(projection.get("generated_at"), datetime)
        and projection["generated_at"].tzinfo is not None
        and projection["generated_at"] <= quote_timestamp
        and projection["generated_at"] < scheduled_kickoff
        and isinstance(projection.get("scheduled_kickoff"), datetime)
        and projection["generated_at"] < projection["scheduled_kickoff"]
        and quote_timestamp < projection["scheduled_kickoff"]
    ]
    return max(eligible, key=lambda row: (row["generated_at"], row.get("projection_id", 0))) if eligible else None


def select_replay_forecast(
    *,
    game: dict,
    quote_timestamp: datetime,
    recorded_projection: dict | None,
    history: list[dict],
    mode: str,
    reconstructed_at: datetime | None = None,
    model_cache: dict | None = None,
) -> dict:
    """Prefer a real pre-quote capture; otherwise build a replay-only forecast."""
    recorded = latest_eligible_projection(
        [recorded_projection] if recorded_projection else [],
        quote_timestamp=quote_timestamp,
        scheduled_kickoff=game["commence_time"],
    )
    if recorded is not None:
        return {
            **recorded,
            "origin": "recorded",
            "data_vintage_policy": "recorded_capture_snapshot",
        }
    if mode != HYBRID_REPLAY_MODE:
        return {
            "origin": "unavailable",
            "status": "unavailable",
            "status_reason": (
                "This run uses recorded projections only and no eligible recorded forecast exists."
            ),
            "data_vintage_policy": "unavailable",
            "source_cutoff": quote_timestamp,
            "training_data_snapshot": [],
            "training_games": 0,
        }

    projection = build_projection(
        {"game": game, "history": history},
        as_of=quote_timestamp,
        phase="replay",
        data_vintage_policy=CURRENT_REVISION_POLICY,
        model_cache=model_cache,
    )
    projection.update({
        "origin": "reconstructed" if projection["status"] == "succeeded" else "unavailable",
        "reconstructed_at": reconstructed_at or datetime.now(UTC),
        "source_cutoff": quote_timestamp,
    })
    return projection


def _settlement_fields(row: dict) -> dict:
    def settle(pick: str | None, odds: object, *, baseline: bool = False):
        if pick is None:
            return "no_wager", None
        if row.get("actual_completed") is not True:
            return "pending", None
        home, away = row.get("actual_home_score"), row.get("actual_away_score")
        if home is None or away is None:
            return "pending", None
        if row["market_type"] == "moneyline":
            side = pick.split("@", 1)[0]
            outcome = settle_moneyline(side, home, away)
            if outcome is None:
                return "unresolved_tie", None
        else:
            outcome = settle_spread(home, away, row.get("home_spread"))
            if outcome is None:
                return "pending", None
            if outcome != "push":
                home_won = outcome == "win"
                picked_home = pick.startswith("home")
                outcome = "win" if home_won == picked_home else "loss"
        profit = net_profit(odds, outcome)
        if profit is None:
            return "invalid_price", None
        return outcome, str(profit)

    model_status, model_profit = settle(row.get("model_pick"), row.get("model_odds"))
    baseline_status, baseline_profit = settle(row.get("baseline_pick"), row.get("baseline_odds"), baseline=True)
    return {
        "model_status": model_status,
        "model_profit": model_profit,
        "baseline_status": baseline_status,
        "baseline_profit": baseline_profit,
    }


def evaluate_market_probabilities(rows: list[dict]) -> dict:
    brier, logloss = [], []
    for row in rows:
        if row.get("market_type") != "moneyline" or not row.get("actual_completed"):
            continue
        home, away = row.get("actual_home_score"), row.get("actual_away_score")
        if home is None or away is None or home == away:
            continue
        hd, ad = american_decimal(row.get("home_h2h_price")), american_decimal(row.get("away_h2h_price"))
        if hd is None or ad is None:
            continue
        hp = (1 / hd) / (1 / hd + 1 / ad)
        outcome = 1.0 if home > away else 0.0
        brier.append((hp - outcome) ** 2)
        clipped = min(max(hp, 1e-15), 1 - 1e-15)
        logloss.append(-(outcome * math.log(clipped) + (1 - outcome) * math.log(1 - clipped)))
    return {
        "matched_rows": len(brier),
        "brier": sum(brier) / len(brier) if brier else None,
        "log_loss": sum(logloss) / len(logloss) if logloss else None,
        "meaning": "No-vig bookmaker moneyline probability scores; ridge forecasts are not probabilities.",
    }


def summarize_rows(rows: list[dict]) -> dict:
    result: dict[str, dict] = {}
    for strategy in ("model", "baseline"):
        settled = [row for row in rows if row.get(f"{strategy}_status") in {"win", "loss", "push"}]
        wins = sum(row[f"{strategy}_status"] == "win" for row in settled)
        losses = sum(row[f"{strategy}_status"] == "loss" for row in settled)
        pushes = sum(row[f"{strategy}_status"] == "push" for row in settled)
        profit = sum((Decimal(str(row[f"{strategy}_profit"])) for row in settled), Decimal(0))
        staked = Decimal(len(settled))
        result[strategy] = {
            "rows": len(rows),
            "wagers": sum(row.get(f"{strategy}_pick") is not None for row in rows),
            "settled": len(settled),
            "unsettled": sum(
                row.get(f"{strategy}_pick") is not None
                and row.get(f"{strategy}_status") in {"pending", "unresolved_tie", "invalid_price"}
                for row in rows
            ),
            "wins": wins,
            "losses": losses,
            "pushes": pushes,
            "stake_settled": float(staked),
            "profit_settled": float(profit),
            "roi_settled": float(profit / staked) if staked else None,
            "staked_unsettled": sum(
                row.get(f"{strategy}_pick") is not None
                and row.get(f"{strategy}_status") in {"pending", "unresolved_tie", "invalid_price"}
                for row in rows
            ),
        }
    return result


def comparison_summary(rows: list[dict]) -> dict:
    model_score_errors, model_margin_errors, model_total_errors = [], [], []
    market_margin_errors, edges, agreements, paired = [], [], [], []
    cumulative = {"model": Decimal(0), "baseline": Decimal(0)}
    for row in rows:
        forecast = row.get("model_forecast") or {}
        home, away = _number(row.get("actual_home_score")), _number(row.get("actual_away_score"))
        pred_home, pred_away = _number(forecast.get("home_points")), _number(forecast.get("away_points"))
        if row.get("actual_completed") and None not in (home, away, pred_home, pred_away):
            model_score_errors.extend([abs(pred_home - home), abs(pred_away - away)])
            model_margin_errors.append(abs((pred_home - pred_away) - (home - away)))
            model_total_errors.append(abs((pred_home + pred_away) - (home + away)))
        line = _number(row.get("home_spread"))
        if row.get("market_type") == "spread" and line is not None:
            market_margin = -line
            if pred_home is not None and pred_away is not None:
                model_margin = pred_home - pred_away
                edges.append(model_margin - market_margin)
                if model_margin != 0 and market_margin != 0:
                    agreements.append((model_margin > 0) == (market_margin > 0))
            if row.get("actual_completed") and home is not None and away is not None:
                market_margin_errors.append(abs(market_margin - (home - away)))
        if row.get("model_status") in {"win", "loss", "push"} and row.get("baseline_status") in {"win", "loss", "push"}:
            model_profit = Decimal(str(row.get("model_profit") or 0))
            baseline_profit = Decimal(str(row.get("baseline_profit") or 0))
            paired.append(float(model_profit - baseline_profit))
        for strategy in cumulative:
            if row.get(f"{strategy}_status") in {"win", "loss", "push"}:
                cumulative[strategy] += Decimal(str(row.get(f"{strategy}_profit") or 0))
            row[f"cumulative_{strategy}_profit"] = float(cumulative[strategy])

    def metric(values: list[float]):
        return {"matched_rows": len(values), "mae": sum(values) / len(values) if values else None}

    return {
        "model_score_error": metric(model_score_errors),
        "model_margin_error": metric(model_margin_errors),
        "model_total_error": metric(model_total_errors),
        "market_implied_margin_error": metric(market_margin_errors),
        "model_minus_market_edge": {
            "matched_rows": len(edges),
            "mean_points": sum(edges) / len(edges) if edges else None,
        },
        "model_market_direction_agreement": {
            "matched_rows": len(agreements),
            "rate": sum(agreements) / len(agreements) if agreements else None,
            "market_margin": "negative home spread; no market score/total is inferred without totals.",
        },
        "paired_model_minus_baseline_profit": {
            "matched_rows": len(paired),
            "profit_difference": sum(paired) if paired else None,
            "same_quote_market_rows_only": True,
        },
        "exposure": {
            "unique_games": len({row.get("game_id") for row in rows}),
            "quote_market_rows": len(rows),
            "warning": "Repeated snapshots are separate $1 wagers and are correlated, not independent games.",
        },
        "cumulative_profit": {
            "model": float(cumulative["model"]),
            "baseline": float(cumulative["baseline"]),
        },
    }


class GameReplayRepository:
    """Owns replay writes; source game, score and odds rows are never modified."""

    def __init__(self, database) -> None:
        self.database = database

    @staticmethod
    def _dicts(cursor, rows):
        columns = [column[0] for column in cursor.description]
        return [dict(zip(columns, row)) for row in rows]

    def create_run(self, *, created_by: str, start_date=None, end_date=None, team=None, bookmaker=None, market=None, game_id: str | None = None) -> str:
        run_id = str(uuid.uuid4())
        settings = {
            "mode": HYBRID_REPLAY_MODE,
            "model_version": MODEL_VERSION,
            "model_config_hash": MODEL_CONFIG_HASH,
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None,
            "team": team,
            "bookmaker": bookmaker,
            "market": market,
            "game_id": game_id,
        }
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT clock_timestamp(), COALESCE(max(snapshot_id), 0)
                       FROM market_intel.gameday_quote_history"""
                )
                cutoff, maximum_snapshot_id = cursor.fetchone()
                settings["replay_as_of"] = _iso(cutoff)
                settings["maximum_snapshot_id"] = maximum_snapshot_id
                cursor.execute(
                    """INSERT INTO market_intel.game_replay_runs
                       (run_id, status, requested_by, settings)
                       VALUES (%s, 'queued', %s, %s::jsonb)""",
                    (run_id, created_by, json.dumps(settings, sort_keys=True)),
                )
                connection.commit()
            finally:
                cursor.close()
        return run_id

    def game_list(
        self, *, start_date=None, end_date=None, team=None, bookmaker=None,
        market=None, limit=50, offset=0,
    ):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT g.game_id, g.commence_time, g.home_team, g.away_team,
                              g.home_score, g.away_score, g.completed,
                              g.canonical_contest_id, g.source_provenance, g.mapping_status, g.score_status
                       FROM market_intel.contest_scores_at(statement_timestamp()) g
                       WHERE g.sport_key = 'americanfootball_ncaaf'
                         AND g.commence_time <= statement_timestamp()
                         AND (%s::date IS NULL OR (g.commence_time AT TIME ZONE 'UTC')::date >= %s)
                         AND (%s::date IS NULL OR (g.commence_time AT TIME ZONE 'UTC')::date <= %s)
                         AND (%s::text IS NULL OR g.home_team ILIKE %s OR g.away_team ILIKE %s)
                         AND (%s::text IS NULL AND %s::text IS NULL OR EXISTS (
                           SELECT 1 FROM market_intel.gameday_quote_history m
                             WHERE m.game_id=g.game_id AND (%s::text IS NULL OR m.bookmaker_key=%s)
                             AND m.snapshot_timestamp <= statement_timestamp()
                             AND m.snapshot_timestamp < g.commence_time
                             AND (%s::text IS NULL OR
                               (%s='moneyline' AND m.home_h2h_price IS NOT NULL AND m.away_h2h_price IS NOT NULL)
                               OR (%s='spread' AND m.home_spread IS NOT NULL AND m.home_spread_price IS NOT NULL))
                         ))
                       ORDER BY g.commence_time DESC, g.game_id LIMIT %s OFFSET %s""",
                    (start_date, start_date, end_date, end_date, team,
                     f"%{team}%" if team else None, f"%{team}%" if team else None,
                     bookmaker, market, bookmaker, bookmaker, market, market, market, limit, offset),
                )
                return self._dicts(cursor, cursor.fetchall())
            finally:
                cursor.close()

    def game_detail(self, game_id: str):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT g.game_id, g.commence_time, g.home_team, g.away_team,
                              g.home_score, g.away_score, g.completed,
                              g.canonical_contest_id, g.source_provenance, g.mapping_status, g.score_status
                       FROM market_intel.contest_scores_at(statement_timestamp()) g
                       WHERE %s = ANY(g.source_game_ids) AND g.sport_key = 'americanfootball_ncaaf'""",
                    (game_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                game = self._dicts(cursor, [row])[0]
                cursor.execute(
                    """SELECT projection_id, phase, generated_at, as_of, scheduled_kickoff,
                              status, status_reason, model_version, model_config_hash,
                              training_data_hash, training_data_snapshot, training_games, forecast,
                              game_id AS source_game_id, canonical_contest_id,
                              conservative_kickoff, mapping_status
                       FROM market_intel.contest_replay_projections WHERE canonical_game_id = %s
                       ORDER BY generated_at, projection_id""",
                    (game["game_id"],),
                )
                captures = self._dicts(cursor, cursor.fetchall())
                for capture in captures:
                    if isinstance(capture.get("training_data_snapshot"), str):
                        capture["training_data_snapshot"] = json.loads(
                            capture["training_data_snapshot"]
                        )
                cursor.execute(
                    """SELECT attempt_id, phase, attempted_at, scheduled_kickoff,
                              source_quote_id, error_category, game_id AS source_game_id
                       FROM market_intel.contest_capture_failures
                       WHERE canonical_game_id=%s ORDER BY attempted_at DESC, attempt_id DESC LIMIT 100""",
                    (game["game_id"],),
                )
                failures = self._dicts(cursor, cursor.fetchall())
                return {"game": game, "projections": captures, "capture_failures": failures}
            finally:
                cursor.close()

    def run_detail(self, run_id: str, *, limit=100, offset=0):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT run_id, status, requested_by, created_at, started_at, finished_at,
                              settings, error_category, summary, cursor_snapshot_id, ledger_rows
                       FROM market_intel.game_replay_runs WHERE run_id = %s""",
                    (run_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                run = dict(zip(("run_id", "status", "requested_by", "created_at", "started_at",
                                "finished_at", "settings", "error_category", "summary",
                                "cursor_snapshot_id", "ledger_rows"), row))
                if isinstance(run.get("settings"), str):
                    run["settings"] = json.loads(run["settings"])
                cursor.execute(
                    """SELECT ledger_id, game_id, snapshot_id, bookmaker_key, market_type,
                              quote_timestamp, scheduled_kickoff, projection_id, model_version,
                              projection_generated_at, projection_as_of,
                              model_config_hash, training_data_hash, model_forecast,
                              COALESCE(forecast_origin, CASE WHEN projection_id IS NOT NULL
                                THEN 'recorded' ELSE 'unavailable' END) AS forecast_origin,
                              COALESCE(forecast_status_reason, CASE WHEN projection_id IS NULL
                                THEN 'Legacy ledger row has no forecast-origin detail.' END)
                                AS forecast_status_reason,
                              reconstructed_at, COALESCE(source_cutoff, quote_timestamp) AS source_cutoff,
                              COALESCE(data_vintage_policy, CASE WHEN projection_id IS NOT NULL
                                THEN 'recorded_capture_snapshot' ELSE 'legacy_unspecified' END)
                                AS data_vintage_policy,
                              training_snapshot_id,
                              training_games,
                              home_spread, away_spread, home_h2h_price,
                              away_h2h_price, home_spread_price, away_spread_price,
                              model_pick, model_odds, model_status, model_profit,
                              baseline_pick, baseline_odds, baseline_status, baseline_profit,
                              actual_home_score, actual_away_score, actual_completed,
                              canonical_contest_id, source_game_id, quote_source_kickoff,
                              source_score_game_id, score_source_kickoff, source_provenance,
                              mapping_status, score_status, settlement_note,
                              market_implied_margin, model_market_edge,
                              SUM(CASE WHEN model_status IN ('win','loss','push') THEN model_profit ELSE 0 END)
                                OVER (ORDER BY quote_timestamp, ledger_id) AS cumulative_model_profit,
                              SUM(CASE WHEN baseline_status IN ('win','loss','push') THEN baseline_profit ELSE 0 END)
                                OVER (ORDER BY quote_timestamp, ledger_id) AS cumulative_baseline_profit
                       FROM market_intel.game_replay_ledger
                       WHERE run_id = %s ORDER BY quote_timestamp, ledger_id LIMIT %s OFFSET %s""",
                    (run_id, limit, offset),
                )
                ledger = self._dicts(cursor, cursor.fetchall())
                for item in ledger:
                    if isinstance(item.get("model_forecast"), str):
                        item["model_forecast"] = json.loads(item["model_forecast"])
                run["ledger"] = ledger
                run["ledger_has_more"] = offset + len(ledger) < run["ledger_rows"]
                run["ledger_limit"] = limit
                run["ledger_offset"] = offset
                summary = run.get("summary") or {}
                if isinstance(summary, str):
                    summary = json.loads(summary)
                run["market_probability_scores"] = summary.get("market_probability_scores")
                run["strategy_summary"] = summary.get("strategy_summary")
                run["comparisons"] = summary.get("comparisons")
                return run
            finally:
                cursor.close()

    def training_snapshot(self, run_id: str, training_snapshot_id: int):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT training_snapshot_id, run_id, training_data_hash,
                              model_version, model_config_hash, data_vintage_policy,
                              training_games, training_data_snapshot, created_at
                       FROM market_intel.game_replay_training_snapshots
                       WHERE run_id=%s AND training_snapshot_id=%s""",
                    (run_id, training_snapshot_id),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                snapshot = self._dicts(cursor, [row])[0]
                if isinstance(snapshot.get("training_data_snapshot"), str):
                    snapshot["training_data_snapshot"] = json.loads(snapshot["training_data_snapshot"])
                return snapshot
            finally:
                cursor.close()

    def list_runs(self, *, limit=25, offset=0, status=None):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT run_id, status, requested_by, created_at, queued_at, started_at,
                              finished_at, settings, error_category, summary, ledger_rows
                       FROM market_intel.game_replay_runs
                       WHERE (%s::text IS NULL OR status=%s)
                       ORDER BY created_at DESC, run_id DESC LIMIT %s OFFSET %s""",
                    (status, status, limit, offset),
                )
                items = self._dicts(cursor, cursor.fetchall())
                for item in items:
                    if isinstance(item.get("settings"), str):
                        item["settings"] = json.loads(item["settings"])
                    if isinstance(item.get("summary"), str):
                        item["summary"] = json.loads(item["summary"])
                return items
            finally:
                cursor.close()

    def capture_candidates(
        self, *, as_of: datetime, limit: int,
        final_window: timedelta = timedelta(minutes=10),
    ):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """SELECT g.game_id, g.commence_time, g.sport_key, g.home_team, g.away_team,
                              COALESCE(s.latest_snapshot_id, 0) AS latest_snapshot_id,
                              p.initial_done, p.final_done,
                              p.last_quote_id, s.latest_quote_time
                       FROM market_intel.canonical_contests g
                       LEFT JOIN LATERAL (
                           SELECT m.snapshot_id AS latest_snapshot_id,
                                  m.snapshot_timestamp AS latest_quote_time
                           FROM market_intel.gameday_quote_history m
                           WHERE m.game_id = g.game_id AND m.snapshot_timestamp <= %s
                             AND m.snapshot_timestamp < g.commence_time
                           ORDER BY m.snapshot_timestamp DESC, m.snapshot_id DESC LIMIT 1
                       ) s ON TRUE
                       LEFT JOIN LATERAL (
                           SELECT bool_or(phase = 'initial' AND status IN ('succeeded','insufficient_data')) AS initial_done,
                                  bool_or(phase = 'final' AND status IN ('succeeded','insufficient_data')) AS final_done,
                                  (array_agg(source_quote_id ORDER BY generated_at DESC)
                                    FILTER (WHERE phase = 'odds' AND status IN ('succeeded','insufficient_data')))[1]
                                    AS last_quote_id
                           FROM market_intel.contest_replay_projections p
                           WHERE p.canonical_game_id = g.game_id AND p.scheduled_kickoff = g.commence_time
                       ) p ON TRUE
                       WHERE g.sport_key = 'americanfootball_ncaaf' AND g.commence_time > %s
                         AND g.mapping_status IN ('exact', 'reconciled')
                         AND g.commence_time <= %s::timestamptz + INTERVAL '14 days'
                         AND (
                           NOT COALESCE(p.initial_done, FALSE)
                           OR (COALESCE(s.latest_snapshot_id, 0) > 0
                               AND s.latest_snapshot_id IS DISTINCT FROM p.last_quote_id)
                           OR (g.commence_time <= %s::timestamptz + %s::interval
                               AND NOT COALESCE(p.final_done, FALSE))
                         )
                       ORDER BY g.commence_time, g.game_id LIMIT %s""",
                    (as_of, as_of, as_of, as_of, final_window, limit),
                )
                return self._dicts(cursor, cursor.fetchall())
            finally:
                cursor.close()

    def save_projection(self, projection: dict, *, generated_at: datetime, source_quote_id: int | None):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """INSERT INTO market_intel.game_replay_projections
                       (game_id, phase, generated_at, as_of, scheduled_kickoff, status,
                        status_reason, model_version, model_config_hash, training_data_hash,
                        training_data_snapshot, training_games, forecast, source_quote_id)
                       SELECT g.game_id, %s, clock_timestamp(), %s, g.commence_time, %s, %s,
                              %s, %s, %s, %s::jsonb, %s, %s::jsonb, %s
                       FROM market_intel.canonical_contests g
                       WHERE g.game_id = %s AND g.sport_key = 'americanfootball_ncaaf'
                         AND clock_timestamp() < g.commence_time
                         AND g.commence_time = %s
                         AND g.mapping_status IN ('exact', 'reconciled')
                       ON CONFLICT DO NOTHING RETURNING projection_id, generated_at""",
                    (projection["phase"], projection["as_of"], projection["status"],
                     projection["status_reason"], projection["model_version"],
                     projection["model_config_hash"], projection["training_data_hash"],
                     json.dumps(projection["training_data_snapshot"], sort_keys=True),
                     projection["training_games"],
                     json.dumps(projection["forecast"], sort_keys=True) if projection["forecast"] else None,
                     source_quote_id, projection["game_id"], projection["scheduled_kickoff"]),
                )
                row = cursor.fetchone()
                connection.commit()
                return row
            finally:
                cursor.close()

    def fail_projection(
        self, game: dict, *, phase: str, as_of: datetime, error_category: str,
        source_quote_id: int | None = None,
    ):
        failed = {
            "game_id": game["game_id"], "phase": phase, "as_of": as_of,
            "scheduled_kickoff": game["commence_time"], "status": "failed",
            "status_reason": error_category, "model_version": MODEL_VERSION,
            "model_config_hash": MODEL_CONFIG_HASH, "training_data_hash": _stable_hash([]),
            "training_data_snapshot": [], "training_games": 0, "forecast": None,
        }
        return self.save_projection(
            failed, generated_at=as_of,
            source_quote_id=source_quote_id if phase == "odds" else None,
        )

    def record_capture_failure(
        self, game: dict, *, phase: str, source_quote_id: int | None,
        error_category: str,
    ):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """INSERT INTO market_intel.game_replay_capture_failures
                       (game_id, phase, scheduled_kickoff, source_quote_id, error_category)
                       SELECT game_id, %s, commence_time, %s, %s
                       FROM market_intel.canonical_contests
                       WHERE game_id=%s AND sport_key='americanfootball_ncaaf'""",
                    (phase, source_quote_id if phase == "odds" else None,
                     error_category, game["game_id"]),
                )
                connection.commit()
            finally:
                cursor.close()

    def claim_run(self):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """WITH candidate AS (
                         SELECT run_id FROM market_intel.game_replay_runs
                         WHERE status = 'queued'
                            OR (status = 'running' AND started_at < clock_timestamp() - INTERVAL '1 hour')
                         ORDER BY queued_at, created_at, run_id LIMIT 1 FOR UPDATE SKIP LOCKED
                       )
                       UPDATE market_intel.game_replay_runs r
                       SET status = 'running', started_at = clock_timestamp()
                       FROM candidate c WHERE r.run_id = c.run_id
                       RETURNING r.run_id, r.settings, r.cursor_snapshot_id""",
                )
                row = cursor.fetchone()
                connection.commit()
                if not row:
                    return None
                settings = row[1] if isinstance(row[1], dict) else json.loads(row[1])
                return {
                    "run_id": str(row[0]),
                    "settings": settings,
                    "cursor_snapshot_id": row[2],
                }
            finally:
                cursor.close()

    def fail_run(self, run_id: str, error_category: str):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """UPDATE market_intel.game_replay_runs
                       SET status='failed', error_category=%s, finished_at=clock_timestamp()
                       WHERE run_id=%s AND status='running'""",
                    (error_category, run_id),
                )
                connection.commit()
            finally:
                cursor.close()

    def retry_run(self, run_id: str) -> bool:
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute(
                    """UPDATE market_intel.game_replay_runs
                       SET status='queued', started_at=NULL, finished_at=NULL,
                           queued_at=clock_timestamp(), error_category=NULL,
                           summary=jsonb_build_object('progress', 'retry_queued',
                             'mode', COALESCE(settings->>'mode', 'recorded_projections_only'))
                       WHERE run_id=%s AND status='failed'""",
                    (run_id,),
                )
                changed = cursor.rowcount == 1
                connection.commit()
                return changed
            finally:
                cursor.close()

    def _aggregate_run(self, cursor, run_id: str) -> dict:
        cursor.execute(
            """WITH base AS (
                 SELECT l.*,
                        (model_forecast->>'home_points')::double precision AS predicted_home,
                        (model_forecast->>'away_points')::double precision AS predicted_away,
                        CASE WHEN home_h2h_price > 0 THEN 1.0 / (1 + home_h2h_price / 100.0)
                             WHEN home_h2h_price < 0 THEN 1.0 / (1 + 100.0 / abs(home_h2h_price::numeric)) END AS home_raw,
                        CASE WHEN away_h2h_price > 0 THEN 1.0 / (1 + away_h2h_price / 100.0)
                             WHEN away_h2h_price < 0 THEN 1.0 / (1 + 100.0 / abs(away_h2h_price::numeric)) END AS away_raw
                 FROM market_intel.game_replay_ledger l WHERE run_id=%s
               ), scored AS (
                 SELECT *,
                   CASE WHEN home_raw IS NOT NULL AND away_raw IS NOT NULL
                     THEN home_raw / (home_raw + away_raw) END AS no_vig_home
                 FROM base
               )
               SELECT COUNT(*) AS ledger_rows, COUNT(DISTINCT game_id) AS unique_games,
                 COUNT(DISTINCT game_id) FILTER (
                   WHERE score_status LIKE 'ambiguous_%%' OR mapping_status LIKE 'ambiguous_%%'
                 ) AS ambiguous_games,
                 COUNT(DISTINCT game_id) FILTER (
                   WHERE score_status='no_eligible_score'
                 ) AS games_without_eligible_scores,
                 COUNT(*) FILTER (WHERE model_pick IS NOT NULL) AS model_wagers,
                 COUNT(*) FILTER (WHERE model_status IN ('win','loss','push')) AS model_settled,
                 COUNT(*) FILTER (WHERE model_status IN ('pending','unresolved_tie','invalid_price')) AS model_unsettled,
                 COUNT(*) FILTER (WHERE model_status='win') AS model_wins,
                 COUNT(*) FILTER (WHERE model_status='loss') AS model_losses,
                 COUNT(*) FILTER (WHERE model_status='push') AS model_pushes,
                 COUNT(*) FILTER (WHERE model_status='unresolved_tie') AS model_unresolved_ties,
                 COUNT(*) FILTER (WHERE model_status='no_wager') AS model_no_wagers,
                 SUM(model_profit) FILTER (WHERE model_status IN ('win','loss','push')) AS model_profit,
                 COUNT(*) FILTER (WHERE baseline_pick IS NOT NULL) AS baseline_wagers,
                 COUNT(*) FILTER (WHERE baseline_status IN ('win','loss','push')) AS baseline_settled,
                 COUNT(*) FILTER (WHERE baseline_status IN ('pending','unresolved_tie','invalid_price')) AS baseline_unsettled,
                 COUNT(*) FILTER (WHERE baseline_status='win') AS baseline_wins,
                 COUNT(*) FILTER (WHERE baseline_status='loss') AS baseline_losses,
                 COUNT(*) FILTER (WHERE baseline_status='push') AS baseline_pushes,
                 COUNT(*) FILTER (WHERE baseline_status='unresolved_tie') AS baseline_unresolved_ties,
                 COUNT(*) FILTER (WHERE baseline_status='no_wager') AS baseline_no_wagers,
                 SUM(baseline_profit) FILTER (WHERE baseline_status IN ('win','loss','push')) AS baseline_profit,
                 COUNT(*) FILTER (WHERE actual_completed AND actual_home_score IS NOT NULL
                   AND actual_away_score IS NOT NULL AND predicted_home IS NOT NULL
                   AND predicted_away IS NOT NULL) AS score_error_rows,
                 AVG((abs(predicted_home-actual_home_score)+abs(predicted_away-actual_away_score))/2)
                   FILTER (WHERE actual_completed AND actual_home_score IS NOT NULL
                     AND actual_away_score IS NOT NULL AND predicted_home IS NOT NULL
                     AND predicted_away IS NOT NULL) AS model_score_mae,
                 AVG(abs((predicted_home-predicted_away)-(actual_home_score-actual_away_score)))
                   FILTER (WHERE actual_completed AND actual_home_score IS NOT NULL
                     AND actual_away_score IS NOT NULL AND predicted_home IS NOT NULL
                     AND predicted_away IS NOT NULL) AS model_margin_mae,
                 AVG(abs((predicted_home+predicted_away)-(actual_home_score+actual_away_score)))
                   FILTER (WHERE actual_completed AND actual_home_score IS NOT NULL
                     AND actual_away_score IS NOT NULL AND predicted_home IS NOT NULL
                     AND predicted_away IS NOT NULL) AS model_total_mae,
                 COUNT(*) FILTER (WHERE actual_completed AND market_implied_margin IS NOT NULL
                   AND actual_home_score IS NOT NULL AND actual_away_score IS NOT NULL) AS market_margin_rows,
                 AVG(abs(market_implied_margin-(actual_home_score-actual_away_score)))
                   FILTER (WHERE actual_completed AND market_implied_margin IS NOT NULL
                     AND actual_home_score IS NOT NULL AND actual_away_score IS NOT NULL) AS market_margin_mae,
                 COUNT(*) FILTER (WHERE market_implied_margin IS NOT NULL
                   AND predicted_home IS NOT NULL AND predicted_away IS NOT NULL) AS edge_rows,
                 AVG((predicted_home-predicted_away)-market_implied_margin)
                   FILTER (WHERE market_implied_margin IS NOT NULL
                     AND predicted_home IS NOT NULL AND predicted_away IS NOT NULL) AS mean_model_market_edge,
                 COUNT(*) FILTER (WHERE market_implied_margin <> 0
                   AND predicted_home-predicted_away <> 0
                   AND predicted_home IS NOT NULL AND predicted_away IS NOT NULL) AS agreement_rows,
                 AVG(CASE WHEN (predicted_home-predicted_away > 0) = (market_implied_margin > 0)
                     THEN 1.0 ELSE 0.0 END)
                   FILTER (WHERE market_implied_margin <> 0
                     AND predicted_home-predicted_away <> 0
                     AND predicted_home IS NOT NULL AND predicted_away IS NOT NULL) AS agreement_rate,
                 COUNT(*) FILTER (WHERE model_status IN ('win','loss','push')
                   AND baseline_status IN ('win','loss','push')) AS paired_rows,
                 SUM(model_profit-baseline_profit) FILTER (WHERE model_status IN ('win','loss','push')
                   AND baseline_status IN ('win','loss','push')) AS paired_profit_difference,
                 COUNT(*) FILTER (WHERE market_type='moneyline' AND actual_completed
                   AND actual_home_score IS NOT NULL AND actual_away_score IS NOT NULL
                   AND actual_home_score <> actual_away_score AND abs(home_h2h_price::numeric) >= 100
                   AND abs(away_h2h_price::numeric) >= 100 AND no_vig_home IS NOT NULL) AS market_probability_rows,
                 AVG(power(no_vig_home-CASE WHEN actual_home_score>actual_away_score THEN 1.0 ELSE 0.0 END,2))
                   FILTER (WHERE market_type='moneyline' AND actual_completed
                     AND actual_home_score IS NOT NULL AND actual_away_score IS NOT NULL
                     AND actual_home_score <> actual_away_score AND abs(home_h2h_price::numeric) >= 100
                     AND abs(away_h2h_price::numeric) >= 100 AND no_vig_home IS NOT NULL) AS market_brier,
                 AVG(CASE WHEN actual_home_score>actual_away_score THEN -ln(no_vig_home)
                          ELSE -ln(1-no_vig_home) END)
                   FILTER (WHERE market_type='moneyline' AND actual_completed
                     AND actual_home_score IS NOT NULL AND actual_away_score IS NOT NULL
                     AND actual_home_score <> actual_away_score AND abs(home_h2h_price::numeric) >= 100
                     AND abs(away_h2h_price::numeric) >= 100 AND no_vig_home IS NOT NULL) AS market_log_loss
               FROM scored""",
            (run_id,),
        )
        values = self._dicts(cursor, cursor.fetchall())[0]
        cursor.execute(
            """SELECT COALESCE(forecast_origin, CASE WHEN projection_id IS NOT NULL
                         THEN 'recorded' ELSE 'unavailable' END) AS forecast_origin,
                      COUNT(*) AS rows,
                      COUNT(*) FILTER (WHERE model_pick IS NOT NULL) AS wagers,
                      COUNT(*) FILTER (WHERE model_status IN ('win','loss','push')) AS settled,
                      SUM(model_profit) FILTER (WHERE model_status IN ('win','loss','push')) AS profit
               FROM market_intel.game_replay_ledger
               WHERE run_id=%s GROUP BY 1""",
            (run_id,),
        )
        origin_summary = {
            origin: {
                "rows": 0,
                "wagers": 0,
                "stake_wagered": 0.0,
                "settled": 0,
                "stake_settled": 0.0,
                "staked_unsettled": 0.0,
                "profit_settled": 0.0,
                "roi_settled": None,
            }
            for origin in ("recorded", "reconstructed", "unavailable")
        }
        for origin, rows, wagers, settled, profit in cursor.fetchall():
            settled = int(settled or 0)
            profit = float(profit) if profit is not None else 0.0
            origin_summary[origin] = {
                "rows": int(rows),
                "wagers": int(wagers),
                "stake_wagered": float(wagers),
                "settled": settled,
                "stake_settled": float(settled),
                "staked_unsettled": float(max(int(wagers) - settled, 0)),
                "profit_settled": profit,
                "roi_settled": profit / settled if settled else None,
            }

        def money(name):
            return float(values[name]) if values[name] is not None else 0.0

        def mae(name, count_name):
            return {
                "matched_rows": int(values[count_name] or 0),
                "mae": float(values[name]) if values[name] is not None else None,
            }

        model_profit, baseline_profit = money("model_profit"), money("baseline_profit")
        model_settled, baseline_settled = int(values["model_settled"]), int(values["baseline_settled"])
        return {
            "ledger_rows": int(values["ledger_rows"]),
            "unique_games": int(values["unique_games"]),
            "ambiguous_games": int(values["ambiguous_games"]),
            "games_without_eligible_scores": int(values["games_without_eligible_scores"]),
            "forecast_origin_counts": {
                origin: origin_summary[origin]["rows"] for origin in origin_summary
            },
            "forecast_origin_results": origin_summary,
            "strategy_summary": {
                "model": {
                    "rows": int(values["ledger_rows"]),
                    "wagers": int(values["model_wagers"]),
                    "settled": model_settled,
                    "unsettled": int(values["model_unsettled"]),
                    "wins": int(values["model_wins"]),
                    "losses": int(values["model_losses"]),
                    "pushes": int(values["model_pushes"]),
                    "unresolved_ties": int(values["model_unresolved_ties"]),
                    "no_wager_rows": int(values["model_no_wagers"]),
                    "stake_settled": float(model_settled),
                    "profit_settled": model_profit,
                    "roi_settled": model_profit / model_settled if model_settled else None,
                    "staked_unsettled": int(values["model_unsettled"]),
                    "unavailable_forecasts": origin_summary.get("unavailable", {}).get("rows", 0),
                    "forecast_origins": origin_summary,
                },
                "baseline": {
                    "rows": int(values["ledger_rows"]),
                    "wagers": int(values["baseline_wagers"]),
                    "settled": baseline_settled,
                    "unsettled": int(values["baseline_unsettled"]),
                    "wins": int(values["baseline_wins"]),
                    "losses": int(values["baseline_losses"]),
                    "pushes": int(values["baseline_pushes"]),
                    "unresolved_ties": int(values["baseline_unresolved_ties"]),
                    "no_wager_rows": int(values["baseline_no_wagers"]),
                    "stake_settled": float(baseline_settled),
                    "profit_settled": baseline_profit,
                    "roi_settled": baseline_profit / baseline_settled if baseline_settled else None,
                    "staked_unsettled": int(values["baseline_unsettled"]),
                },
            },
            "market_probability_scores": {
                "matched_rows": int(values["market_probability_rows"]),
                "brier": values["market_brier"],
                "log_loss": values["market_log_loss"],
                "meaning": "No-vig bookmaker moneyline probability scores; ridge forecasts are not probabilities.",
            },
            "comparisons": {
                "model_score_error": mae("model_score_mae", "score_error_rows"),
                "model_margin_error": mae("model_margin_mae", "score_error_rows"),
                "model_total_error": mae("model_total_mae", "score_error_rows"),
                "market_implied_margin_error": mae("market_margin_mae", "market_margin_rows"),
                "model_minus_market_edge": {
                    "matched_rows": int(values["edge_rows"]),
                    "mean_points": values["mean_model_market_edge"],
                },
                "model_market_direction_agreement": {
                    "matched_rows": int(values["agreement_rows"]),
                    "rate": values["agreement_rate"],
                    "market_margin": "negative home spread; no market score/total is inferred without totals.",
                },
                "paired_model_minus_baseline_profit": {
                    "matched_rows": int(values["paired_rows"]),
                    "profit_difference": (
                        float(values["paired_profit_difference"])
                        if values["paired_profit_difference"] is not None else None
                    ),
                    "same_quote_market_rows_only": True,
                },
                "exposure": {
                    "unique_games": int(values["unique_games"]),
                    "quote_market_rows": int(values["ledger_rows"]),
                    "warning": "Repeated snapshots are separate $1 wagers and are correlated, not independent games.",
                },
                "cumulative_profit": {
                    "model": model_profit,
                    "baseline": baseline_profit,
                },
            },
        }

    def process_run(self, claimed: dict, *, batch_limit=1000):
        run_id, settings = claimed["run_id"], claimed["settings"]
        mode = settings.get("mode", RECORDED_ONLY_MODE)
        if mode == HYBRID_REPLAY_MODE:
            batch_limit = min(batch_limit, 50)
        connection = self.database.connect()
        cursor = connection.cursor()
        try:
            cursor.execute(
                """SELECT g.game_id, g.commence_time, g.home_team, g.away_team,
                          g.home_score, g.away_score, g.completed,
                          m.snapshot_id, m.bookmaker_key, m.snapshot_timestamp,
                          m.home_spread, m.home_spread_price, m.away_spread,
                          m.away_spread_price, m.home_h2h_price, m.away_h2h_price,
                          g.canonical_contest_id, m.source_game_id, m.quote_source_kickoff,
                          g.source_score_game_id, g.score_source_kickoff,
                          g.source_provenance, g.mapping_status, g.score_status
                   FROM market_intel.gameday_quote_history m
                   JOIN market_intel.contest_scores_at(%s::timestamptz) g USING(game_id)
                   WHERE m.snapshot_id > %s AND g.sport_key='americanfootball_ncaaf'
                     AND (%s::text IS NULL OR %s = ANY(g.source_game_ids))
                     AND m.snapshot_id <= %s
                     AND g.commence_time < %s::timestamptz
                     AND m.bookmaker_key IS NOT NULL
                     AND m.snapshot_timestamp <= %s::timestamptz
                     AND m.snapshot_timestamp < g.commence_time
                     AND (%s::date IS NULL OR (g.commence_time AT TIME ZONE 'UTC')::date >= %s)
                     AND (%s::date IS NULL OR (g.commence_time AT TIME ZONE 'UTC')::date <= %s)
                     AND (%s::text IS NULL OR g.home_team ILIKE %s OR g.away_team ILIKE %s)
                     AND (%s::text IS NULL OR m.bookmaker_key = %s)
                   ORDER BY m.snapshot_id LIMIT %s""",
                (settings["replay_as_of"], claimed.get("cursor_snapshot_id", 0),
                 settings.get("game_id"), settings.get("game_id"),
                 settings["maximum_snapshot_id"], settings["replay_as_of"],
                 settings["replay_as_of"],
                 settings.get("start_date"), settings.get("start_date"),
                 settings.get("end_date"), settings.get("end_date"),
                 settings.get("team"), f"%{settings['team']}%" if settings.get("team") else None,
                 f"%{settings['team']}%" if settings.get("team") else None,
                 settings.get("bookmaker"), settings.get("bookmaker"), batch_limit + 1),
            )
            quotes = self._dicts(cursor, cursor.fetchall())
            has_more = len(quotes) > batch_limit
            quotes = quotes[:batch_limit]
            reconstruction_history = []
            if mode == HYBRID_REPLAY_MODE and quotes:
                latest_kickoff = max(quote["commence_time"] for quote in quotes)
                earliest_history_boundary = min(
                    quote["snapshot_timestamp"] for quote in quotes
                ) - RECONSTRUCTION_COMPLETION_GUARD
                cursor.execute(
                    """WITH history AS (
                       SELECT game_id, commence_time, home_team, away_team,
                              home_score, away_score, completed, last_update AS score_last_update,
                              canonical_contest_id, source_score_game_id AS source_score_game_id,
                              source_game_ids, source_provenance, mapping_status,
                              score_source_kickoff, score_status
                       FROM market_intel.contest_scores_at(%s::timestamptz)
                       WHERE sport_key='americanfootball_ncaaf'
                         AND mapping_status IN ('exact','reconciled')
                         AND score_status='completed' AND completed IS TRUE
                         AND home_score IS NOT NULL AND away_score IS NOT NULL
                         AND home_score >= 0 AND away_score >= 0
                         AND commence_time < %s
                       )
                       SELECT * FROM history WHERE commence_time >= %s::timestamptz
                       UNION ALL
                       (SELECT * FROM history WHERE commence_time < %s::timestamptz
                        ORDER BY commence_time DESC, game_id DESC LIMIT 5000)""",
                    (settings["replay_as_of"], latest_kickoff,
                     earliest_history_boundary, earliest_history_boundary),
                )
                reconstruction_history = self._dicts(cursor, cursor.fetchall())
            reconstruction_cache = {}
            model_cache = {}
            training_snapshot_cache = {}
            inserted_count = 0
            for quote in quotes:
                game = {
                    "game_id": quote["game_id"],
                    "commence_time": quote["commence_time"],
                    "home_team": quote["home_team"],
                    "away_team": quote["away_team"],
                    "home_score": quote["home_score"],
                    "away_score": quote["away_score"],
                    "completed": quote["completed"],
                    "score_status": quote["score_status"],
                }
                if settings.get("market") not in {None, "moneyline", "spread"}:
                    continue
                cursor.execute(
                    """SELECT projection_id, generated_at, as_of, scheduled_kickoff, model_version,
                           model_config_hash, training_data_hash, training_data_snapshot, training_games,
                           status, status_reason, forecast
                       FROM market_intel.contest_replay_projections
                       WHERE canonical_game_id=%s AND generated_at <= %s AND generated_at < scheduled_kickoff
                         AND status='succeeded'
                         AND mapping_status IN ('exact', 'reconciled')
                         AND generated_at < %s AND %s < scheduled_kickoff
                       ORDER BY generated_at DESC, projection_id DESC LIMIT 1""",
                    (quote["game_id"], quote["snapshot_timestamp"], game["commence_time"],
                     quote["snapshot_timestamp"]),
                )
                result = cursor.fetchone()
                recorded_projection = None
                if result:
                    recorded_projection = {
                        "projection_id": result[0], "generated_at": result[1],
                        "as_of": result[2], "scheduled_kickoff": result[3],
                        "model_version": result[4], "model_config_hash": result[5],
                        "training_data_hash": result[6],
                        "training_data_snapshot": result[7] if isinstance(result[7], list) else
                            json.loads(result[7]) if result[7] else [],
                        "training_games": result[8],
                        "status": result[9], "status_reason": result[10],
                        "forecast": result[11] if isinstance(result[11], dict) else
                            json.loads(result[11]) if result[11] else None,
                    }
                cache_key = (
                    game["game_id"], quote["snapshot_timestamp"],
                    game["home_team"], game["away_team"],
                    recorded_projection.get("projection_id") if recorded_projection else None,
                )
                projection = reconstruction_cache.get(cache_key)
                if projection is None:
                    projection = select_replay_forecast(
                        game=game,
                        quote_timestamp=quote["snapshot_timestamp"],
                        recorded_projection=recorded_projection,
                        history=reconstruction_history,
                        mode=mode,
                        model_cache=model_cache,
                    )
                    reconstruction_cache[cache_key] = projection
                record = _ledger_row(run_id, game, quote, projection)
                for row in record["rows"]:
                    if settings.get("market") and row["market_type"] != settings["market"]:
                        continue
                    row.update(_settlement_fields(row))
                    training_snapshot_id = None
                    if (
                        row["data_vintage_policy"] in {
                            CURRENT_REVISION_POLICY, "recorded_capture_snapshot",
                        }
                        and row["training_data_hash"]
                    ):
                        snapshot_key = (
                            row["training_data_hash"],
                            row["data_vintage_policy"],
                            row["model_version"],
                            row["model_config_hash"],
                        )
                        training_snapshot_id = training_snapshot_cache.get(snapshot_key)
                        if training_snapshot_id is None:
                            cursor.execute(
                                """INSERT INTO market_intel.game_replay_training_snapshots
                                   (run_id, training_data_hash, model_version, model_config_hash,
                                    data_vintage_policy, training_games, training_data_snapshot)
                                   VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)
                                   ON CONFLICT (
                                     run_id, training_data_hash, data_vintage_policy,
                                     model_version, model_config_hash
                                   ) DO NOTHING""",
                                (
                                    run_id, row["training_data_hash"], row["model_version"],
                                    row["model_config_hash"], row["data_vintage_policy"],
                                    row["training_games"],
                                    json.dumps(row["training_data_snapshot"], sort_keys=True),
                                ),
                            )
                            cursor.execute(
                                """SELECT training_snapshot_id
                                   FROM market_intel.game_replay_training_snapshots
                                   WHERE run_id=%s AND training_data_hash=%s
                                     AND data_vintage_policy=%s AND model_version=%s
                                     AND model_config_hash=%s""",
                                (
                                    run_id, row["training_data_hash"], row["data_vintage_policy"],
                                    row["model_version"], row["model_config_hash"],
                                ),
                            )
                            training_snapshot_id = cursor.fetchone()[0]
                            training_snapshot_cache[snapshot_key] = training_snapshot_id
                    cursor.execute(
                        """INSERT INTO market_intel.game_replay_ledger
                           (run_id, game_id, snapshot_id, bookmaker_key, market_type, quote_timestamp,
                            scheduled_kickoff, projection_id, projection_generated_at, projection_as_of,
                            model_version, model_config_hash, training_data_hash, model_forecast,
                            forecast_origin, forecast_status_reason, reconstructed_at, source_cutoff,
                            data_vintage_policy, training_snapshot_id, training_games,
                            home_spread, away_spread, home_h2h_price, away_h2h_price,
                            home_spread_price, away_spread_price, model_pick, model_odds,
                            baseline_pick, baseline_odds, actual_home_score, actual_away_score,
                            actual_completed, settlement_note, market_implied_margin, model_market_edge,
                            model_status, model_profit, baseline_status, baseline_profit,
                            canonical_contest_id, source_game_id, quote_source_kickoff,
                            source_score_game_id, score_source_kickoff, source_provenance,
                            mapping_status, score_status)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,
                                   %s,%s,%s,%s,%s,%s,%s::jsonb,
                                   %s,%s,%s,%s,%s,%s,%s,
                                   %s,%s,%s,%s,%s,%s,%s,
                                   %s,%s,%s,%s,%s,%s,%s,
                                   %s,%s,%s,%s,%s,%s,%s,
                                   %s,%s,%s,%s,%s::jsonb,%s,%s)
                           ON CONFLICT (run_id, snapshot_id, market_type) DO NOTHING""",
                        (run_id, row["game_id"], row["snapshot_id"], row["bookmaker_key"],
                         row["market_type"], row["quote_timestamp"], row["scheduled_kickoff"],
                         row["projection_id"], row["projection_generated_at"], row["projection_as_of"],
                         row["model_version"], row["model_config_hash"], row["training_data_hash"],
                         json.dumps(row["model_forecast"]) if row["model_forecast"] else None,
                         row["forecast_origin"], row["forecast_status_reason"], row["reconstructed_at"],
                         row["source_cutoff"], row["data_vintage_policy"],
                         training_snapshot_id,
                         row["training_games"],
                         row["home_spread"], row["away_spread"], row["home_h2h_price"],
                         row["away_h2h_price"], row["home_spread_price"], row["away_spread_price"],
                         row["model_pick"], row["model_odds"], row["baseline_pick"],
                         row["baseline_odds"], row["actual_home_score"], row["actual_away_score"],
                         row["actual_completed"], row["settlement_note"], row["market_implied_margin"],
                         (
                             row["model_forecast"]["home_margin"] + row["home_spread"]
                             if row["market_type"] == "spread" and row["model_forecast"]
                             and _number(row["home_spread"]) is not None else None
                         ), row["model_status"], row["model_profit"], row["baseline_status"],
                         row["baseline_profit"],
                         row["canonical_contest_id"], row["source_game_id"], row["quote_source_kickoff"],
                         row["source_score_game_id"], row["score_source_kickoff"],
                         json.dumps(row["source_provenance"], default=str),
                         row["mapping_status"], row["score_status"]),
                    )
                    inserted_count += max(cursor.rowcount, 0)

            last_snapshot_id = quotes[-1]["snapshot_id"] if quotes else claimed.get("cursor_snapshot_id", 0)
            if has_more:
                cursor.execute(
                    """UPDATE market_intel.game_replay_runs
                       SET status='queued', started_at=NULL, cursor_snapshot_id=%s,
                           queued_at=clock_timestamp(), ledger_rows=ledger_rows+%s,
                           summary=jsonb_build_object('ledger_rows', ledger_rows+%s,
                             'progress', 'processing', 'mode', %s::text)
                       WHERE run_id=%s AND status='running'""",
                    (last_snapshot_id, inserted_count, inserted_count, mode, run_id),
                )
            else:
                cursor.execute(
                    """UPDATE market_intel.game_replay_runs
                       SET cursor_snapshot_id=%s, ledger_rows=ledger_rows+%s
                       WHERE run_id=%s AND status='running'""",
                    (last_snapshot_id, inserted_count, run_id),
                )
                summary = self._aggregate_run(cursor, run_id)
                summary["mode"] = mode
                summary["data_vintage_note"] = (
                    "Reconstructed forecasts use the currently stored final score revisions, limited to "
                    "contests kicked off at least 24 hours before each quote. The 24-hour guard is only a "
                    "conservative availability proxy; revisions after a quote may still be included, so "
                    "this is a scenario backtest, not point-in-time proof."
                    if mode == HYBRID_REPLAY_MODE else
                    "Recorded forecasts retain their capture-time score snapshots; legacy runs without a "
                    "mode remain recorded-only."
                )
                model_summary = summary["strategy_summary"]["model"]
                if model_summary["wagers"] == 0:
                    summary["model_result_note"] = (
                        "No model wagers were placed; profit is not evidence of zero performance."
                    )
                elif model_summary["settled"] == 0:
                    summary["model_result_note"] = (
                        "Model wagers exist but none have settled; profit is not yet a measured zero."
                    )
                else:
                    summary["model_result_note"] = (
                        "Profit is the settled result of repeated hypothetical $1 wagers; a zero value "
                        "with settled wagers is an actual zero net gain."
                    )
                summary["status"] = (
                    "no_eligible_rows" if not summary["ledger_rows"] else
                    "ambiguous_matches" if summary["ambiguous_games"] else "eligible_rows"
                )
                summary["reason"] = (
                    "No pre-kickoff quote snapshots meet the frozen run cutoff and filters."
                    if not summary["ledger_rows"] else
                    "Ambiguous source matches are unresolved; their wagers are not settled."
                    if summary["ambiguous_games"] else None
                )
                cursor.execute(
                    """UPDATE market_intel.game_replay_runs
                       SET status='completed', finished_at=clock_timestamp(), summary=%s::jsonb
                       WHERE run_id=%s AND status='running'""",
                    (json.dumps(summary, sort_keys=True, default=float), run_id),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def run_worker(self, *, max_runs: int = 2):
        completed = 0
        for _ in range(max_runs):
            claimed = self.claim_run()
            if claimed is None:
                break
            try:
                self.process_run(claimed)
                completed += 1
            except Exception:
                logger.warning(
                    "Game replay run failed",
                    extra={
                        "run_id": claimed["run_id"],
                        "error_category": "replay_processing_failed",
                    },
                )
                self.fail_run(claimed["run_id"], "replay_processing_failed")
        return completed


def capture_tick(repository, source, *, now: datetime | None = None, limit: int = 100, final_window: timedelta = timedelta(minutes=10)):
    """Capture a bounded number of forecasts; DB insertion rechecks kickoff."""
    now = now or datetime.now(UTC)
    captured = []
    failures = 0
    for candidate in repository.capture_candidates(
        as_of=now, limit=limit, final_window=final_window
    ):
        kickoff = candidate["commence_time"]
        if kickoff.tzinfo is None or kickoff <= now:
            continue
        due_final = now >= kickoff - final_window and not candidate.get("final_done")
        phases = []
        if not candidate.get("initial_done"):
            phases.append("initial")
        if (
            candidate.get("latest_snapshot_id")
            and candidate["latest_snapshot_id"] != candidate.get("last_quote_id")
        ):
            phases.append("odds")
        if due_final:
            phases.append("final")
        base_projection = None
        for phase in phases:
            quote_id = candidate.get("latest_snapshot_id") if phase == "odds" else None
            try:
                if base_projection is None:
                    raw = source.load_game(candidate["game_id"], as_of=now)
                    if raw is None:
                        raise ValueError("game_not_available_at_cutoff")
                    base_projection = build_projection(raw, as_of=now, phase=phase)
                projection = {**base_projection, "phase": phase}
                result = repository.save_projection(
                    projection, generated_at=datetime.now(UTC), source_quote_id=quote_id
                )
                if result:
                    captured.append(projection["game_id"])
            except Exception:
                failures += 1
                logger.warning(
                    "Game replay projection capture failed",
                    extra={"game_id": candidate["game_id"], "phase": phase},
                )
                try:
                    repository.fail_projection(
                        candidate, phase=phase, as_of=now, error_category="projection_capture_failed",
                        source_quote_id=quote_id,
                    )
                except Exception:
                    logger.warning(
                        "Game replay capture failure could not be persisted",
                        extra={"game_id": candidate["game_id"], "phase": phase},
                    )
                try:
                    repository.record_capture_failure(
                        candidate, phase=phase, source_quote_id=quote_id,
                        error_category="projection_capture_failed",
                    )
                except Exception:
                    logger.warning(
                        "Game replay capture failure audit could not be persisted",
                        extra={"game_id": candidate["game_id"], "phase": phase},
                    )
    if failures:
        raise RuntimeError(f"Projection capture failed for {failures} attempts; inspect capture audit.")
    return captured
