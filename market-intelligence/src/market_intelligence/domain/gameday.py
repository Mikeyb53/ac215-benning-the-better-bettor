"""Read-only, point-in-time NCAAF matchup forecasts and quote analysis."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from itertools import product
import math
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from market_intelligence.shared.database import Database

UTC = timezone.utc
SPORT_KEY = "americanfootball_ncaaf"
INJURY_LOOKBACK = timedelta(days=7)
RIDGE_LAMBDA = 10.0
MIN_TRAIN_GAMES = 30
MIN_HELDOUT_GAMES = 5
MIN_RESEARCH_PROBABILITY_GAMES = 100

_VISIBLE_CONTESTS = """
    WITH params AS (SELECT %s::timestamptz AS now),
    scheduled AS (
        SELECT c.*, COALESCE(latest.commence_time, c.commence_time) AS display_commence_time,
               latest.snapshot_timestamp AS schedule_observed_at,
               latest.game_id AS schedule_source_game_id,
               schedules.schedule_count > 1 OR schedules.first_kickoff <> c.commence_time
                   AS schedule_conflict,
               finals.score_count
        FROM market_intel.canonical_contests c
        CROSS JOIN params p
        LEFT JOIN LATERAL (
            SELECT g.game_id, g.commence_time, m.snapshot_timestamp
            FROM game_tracker.games g
            JOIN game_tracker.market_snapshots m ON m.game_id = g.game_id
            WHERE g.game_id = ANY(c.source_game_ids) AND m.snapshot_timestamp <= p.now
            ORDER BY m.snapshot_timestamp DESC, g.commence_time, g.game_id
            LIMIT 1
        ) latest ON TRUE
        CROSS JOIN LATERAL (
            SELECT count(DISTINCT g.commence_time) AS schedule_count,
                   min(g.commence_time) AS first_kickoff
            FROM game_tracker.games g WHERE g.game_id = ANY(c.source_game_ids)
        ) schedules
        CROSS JOIN LATERAL (
            SELECT count(DISTINCT (s.home_score, s.away_score)) AS score_count
            FROM game_tracker.scores s
            WHERE s.game_id = ANY(c.source_game_ids) AND s.completed IS TRUE
              AND s.home_score >= 0 AND s.away_score >= 0
              AND s.last_update <= p.now AND c.commence_time <= p.now
        ) finals
        WHERE c.sport_key = %s AND c.mapping_status IN ('exact', 'reconciled')
          AND EXISTS (
              SELECT 1 FROM game_tracker.games candidate
              WHERE candidate.game_id = ANY(c.source_game_ids)
                AND candidate.commence_time > p.now - INTERVAL '6 hours'
          )
    )
    SELECT game_id, commence_time, sport_key, home_team, away_team,
           canonical_contest_id, source_game_ids, source_provenance, mapping_status,
           display_commence_time, schedule_observed_at, schedule_source_game_id,
           schedule_conflict,
           CASE WHEN display_commence_time <= p.now THEN 'started' ELSE 'scheduled' END AS game_status
    FROM scheduled CROSS JOIN params p
    WHERE display_commence_time > p.now - INTERVAL '6 hours' AND score_count <> 1
"""
_GAME_FIELDS = (
    "game_id", "commence_time", "sport", "home_team", "away_team",
    "canonical_contest_id", "source_game_ids", "source_provenance", "mapping_status",
    "display_commence_time", "schedule_observed_at", "schedule_source_game_id",
    "schedule_conflict", "game_status",
)


class GamedayRepository(Protocol):
    def list_upcoming(self, *, as_of: datetime, limit: int, offset: int = 0) -> list[dict]: ...

    def load_game(self, game_id: str, *, as_of: datetime) -> dict | None: ...

    def quote_history(
        self, game_id: str, *, as_of: datetime, now: datetime, limit: int, offset: int,
    ) -> list[dict] | None: ...


def american_decimal(american: int | float | None) -> float | None:
    if isinstance(american, bool) or not isinstance(american, (int, float)):
        return None
    if not math.isfinite(american) or not float(american).is_integer() or abs(american) < 100:
        return None
    return 1 + (american / 100 if american > 0 else 100 / abs(american))


def _finite_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def scan_arbitrage(quotes: list[dict], budget: float) -> list[dict]:
    """Compare opposite outcomes across distinct books for this selected event."""
    if not math.isfinite(budget) or budget <= 0 or budget > 100_000:
        raise ValueError("budget must be finite and between 0 and 100000.")
    by_book: dict[str, dict] = {}
    for quote in quotes:
        book = quote.get("bookmaker_key")
        if not isinstance(book, str) or not book:
            continue
        previous = by_book.get(book)
        timestamp = quote.get("snapshot_timestamp")
        previous_timestamp = previous.get("snapshot_timestamp") if previous else None
        if (
            previous is None
            or (isinstance(timestamp, datetime)
                and (not isinstance(previous_timestamp, datetime) or timestamp > previous_timestamp))
            or (timestamp is None and previous_timestamp is None)
        ):
            by_book[book] = quote
    candidates: list[dict] = []
    for home_quote, away_quote in product(by_book.values(), repeat=2):
        if home_quote["bookmaker_key"] == away_quote["bookmaker_key"]:
            continue
        quote = {
            **home_quote,
            "bookmaker_key": f"{home_quote['bookmaker_key']} / {away_quote['bookmaker_key']}",
            "home_bookmaker_key": home_quote["bookmaker_key"],
            "away_bookmaker_key": away_quote["bookmaker_key"],
            "away_snapshot_timestamp": away_quote["snapshot_timestamp"],
            "away_spread": away_quote.get("away_spread"),
            "away_spread_price": away_quote.get("away_spread_price"),
            "away_h2h_price": away_quote.get("away_h2h_price"),
            "freshness": (
                "fresh" if home_quote.get("freshness") == away_quote.get("freshness") == "fresh"
                else "stale_or_unknown"
            ),
        }
        moneyline = [
            ("home", american_decimal(quote.get("home_h2h_price"))),
            ("away", american_decimal(quote.get("away_h2h_price"))),
        ]
        if all(value is not None for _, value in moneyline):
            inverse_sum = sum(1 / value for _, value in moneyline)
            if inverse_sum < 1:
                _append_candidate(
                    candidates, "moneyline", quote, moneyline, inverse_sum, budget,
                    "Verify both bookmakers use identical two-way, overtime, void and settlement rules.",
                )

        spread = [
            ("home", _finite_number(quote.get("home_spread")),
             american_decimal(quote.get("home_spread_price"))),
            ("away", _finite_number(quote.get("away_spread")),
             american_decimal(quote.get("away_spread_price"))),
        ]
        if all(value is not None for _, _, value in spread):
            home_line, away_line = spread[0][1], spread[1][1]
            if home_line == -away_line:
                inverse_sum = sum(1 / value for _, _, value in spread)
                if inverse_sum < 1:
                    push_note = (
                        "Equal-and-opposite identical lines may push together; "
                        "verify both bookmakers' settlement rules. A push returns stakes, not profit."
                    )
                    _append_candidate(
                        candidates, "spread", quote,
                        [(spread[0][0], spread[0][2]),
                         (spread[1][0], spread[1][2])],
                        inverse_sum, budget, push_note,
                        line=home_line,
                    )
    return candidates


def _append_candidate(
    results: list[dict], market: str, quote: dict, sides: list[tuple[str, float]],
    inverse_sum: float, budget: float, note: str, *, line: float | None = None,
) -> None:
    total_stake = round(budget, 2)
    if total_stake <= 0:
        return
    amounts = []
    for side, decimal in sides:
        stake = total_stake * (1 / decimal) / inverse_sum
        amounts.append({
            "side": side,
            "bookmaker_key": quote[f"{side}_bookmaker_key"],
            "quote_timestamp": (
                quote["snapshot_timestamp"] if side == "home"
                else quote["away_snapshot_timestamp"]
            ),
            "american_odds": quote[f"{side}_{'h2h' if market == 'moneyline' else 'spread'}_price"],
            "hypothetical_stake": round(stake, 2),
            "decimal_odds": decimal,
        })
    remainder = round(total_stake - sum(leg["hypothetical_stake"] for leg in amounts), 2)
    if amounts and remainder:
        amounts[0]["hypothetical_stake"] = round(
            amounts[0]["hypothetical_stake"] + remainder, 2
        )
    legs = amounts
    payout = min(leg["hypothetical_stake"] * leg["decimal_odds"] for leg in legs)
    profit = round(payout - total_stake, 2)
    if profit <= 0:
        return
    results.append({
        "market": market,
        "bookmaker_key": quote["bookmaker_key"],
        "line": line,
        "inverse_odds_sum": inverse_sum,
        "hypothetical_total_stake": round(total_stake, 2),
        "hypothetical_gross_payout": round(payout, 2),
        "hypothetical_profit": profit,
        "quote_timestamp": quote["snapshot_timestamp"],
        "freshness": quote.get("freshness", "unknown"),
        "executable": False,
        "settlement_warning": note,
        "legs": legs,
    })


def _solve(
    matrix: list[list[float]] | NDArray[np.float64],
    target: list[float] | NDArray[np.float64],
) -> list[float] | None:
    try:
        coefficients = np.linalg.solve(
            np.asarray(matrix, dtype=np.float64), np.asarray(target, dtype=np.float64)
        )
    except np.linalg.LinAlgError:
        return None
    if not np.isfinite(coefficients).all():
        raise ValueError("nonfinite_model_coefficients")
    return coefficients.tolist()


def _design_rows(games: list[dict], teams: list[str]) -> tuple[list[list[float]], list[float]]:
    indexes = {team: index for index, team in enumerate(teams)}
    width = 2 + 2 * len(teams)
    rows, values = [], []
    for game in games:
        for team, opponent, score, home in (
            (game["home_team"], game["away_team"], game["home_score"], True),
            (game["away_team"], game["home_team"], game["away_score"], False),
        ):
            vector = [0.0] * width
            vector[0] = 1.0
            vector[1] = 1.0 if home else -1.0
            vector[2 + indexes[team]] = 1.0
            vector[2 + len(teams) + indexes[opponent]] = 1.0
            rows.append(vector)
            values.append(float(score))
    return rows, values


def _fit(games: list[dict], teams: list[str]) -> list[float] | None:
    if not games:
        return None
    indexes = {team: index for index, team in enumerate(teams)}
    width = 2 + 2 * len(teams)
    gram = np.zeros((width, width), dtype=np.float64)
    target = np.zeros(width, dtype=np.float64)
    # Each score row has four nonzero features; never materialize the dense design matrix.
    for game in games:
        for team, opponent, score, home in (
            (game["home_team"], game["away_team"], game["home_score"], True),
            (game["away_team"], game["home_team"], game["away_score"], False),
        ):
            active = (
                (0, 1.0), (1, 1.0 if home else -1.0),
                (2 + indexes[team], 1.0),
                (2 + len(teams) + indexes[opponent], 1.0),
            )
            for left, left_value in active:
                target[left] += left_value * float(score)
                for right, right_value in active:
                    gram[left, right] += left_value * right_value
    for index in range(1, width):
        gram[index, index] += RIDGE_LAMBDA
    return _solve(gram, target)


def _predict(game: dict, teams: list[str], coefficients: list[float]) -> tuple[float, float] | None:
    indexes = {team: index for index, team in enumerate(teams)}
    if game["home_team"] not in indexes or game["away_team"] not in indexes:
        return None

    def score(team: str, opponent: str, home: bool) -> float:
        return max(0.0, (
            coefficients[0] + coefficients[1] * (1 if home else -1)
            + coefficients[2 + indexes[team]]
            + coefficients[2 + len(teams) + indexes[opponent]]
        ))

    return (
        score(game["home_team"], game["away_team"], True),
        score(game["away_team"], game["home_team"], False),
    )


def _valid_games(raw_games: list[dict], before: datetime) -> list[dict]:
    games = []
    for game in raw_games:
        kickoff = game.get("commence_time")
        home, away = _finite_number(game.get("home_score")), _finite_number(game.get("away_score"))
        if (
            not isinstance(kickoff, datetime) or kickoff.tzinfo is None or kickoff >= before
            or game.get("completed") is not True or home is None or away is None
            or home < 0 or away < 0 or home != int(home) or away != int(away)
            or not game.get("home_team") or not game.get("away_team")
        ):
            continue
        games.append({**game, "home_score": int(home), "away_score": int(away)})
    return sorted(games, key=lambda item: (item["commence_time"], item["game_id"]))


def _evaluation(games: list[dict], *, include_research_residuals: bool = False) -> dict:
    dates = sorted({game["commence_time"].date() for game in games})
    train_end = max(1, int(len(dates) * 0.7))
    calibration_end = max(train_end + 1, int(len(dates) * 0.85))
    if len(dates) - calibration_end < 1:
        return {"available": False, "reason": "Not enough distinct dates for chronological calibration and test periods."}
    calibration_from, test_from = dates[train_end], dates[calibration_end]
    train = [game for game in games if game["commence_time"].date() < calibration_from]
    calibration = [
        game for game in games
        if calibration_from <= game["commence_time"].date() < test_from
    ]
    heldout = [game for game in games if game["commence_time"].date() >= test_from]
    teams = sorted({team for game in train for team in (game["home_team"], game["away_team"])})
    if (
        len(train) < MIN_TRAIN_GAMES or len(calibration) < MIN_HELDOUT_GAMES
        or len(heldout) < MIN_HELDOUT_GAMES
    ):
        return {"available": False, "reason": "Insufficient chronological training, calibration, or test games."}
    coefficients = _fit(train, teams)
    if coefficients is None:
        return {"available": False, "reason": "Model could not be fit to the training history."}
    def errors_for(group: list[dict]) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
        margins, totals, scores = [], [], []
        for game in group:
            prediction = _predict(game, teams, coefficients)
            if prediction is None:
                continue
            predicted_home, predicted_away = prediction
            actual_margin = game["home_score"] - game["away_score"]
            predicted_margin = predicted_home - predicted_away
            actual_total = game["home_score"] + game["away_score"]
            predicted_total = predicted_home + predicted_away
            margins.append((predicted_margin - actual_margin, abs(predicted_margin - actual_margin)))
            totals.append((predicted_total - actual_total, abs(predicted_total - actual_total)))
            scores.extend([
                (predicted_home - game["home_score"], abs(predicted_home - game["home_score"])),
                (predicted_away - game["away_score"], abs(predicted_away - game["away_score"])),
            ])
        return margins, totals, scores

    calibration_margins, _, calibration_scores = errors_for(calibration)
    margins, totals, scores = errors_for(heldout)
    if len(calibration_margins) < MIN_HELDOUT_GAMES or len(margins) < MIN_HELDOUT_GAMES:
        return {"available": False, "reason": "Too few calibration/test games have teams represented in training."}

    def metrics(errors: list[tuple[float, float]]) -> dict:
        mean_error = sum(error for error, _ in errors) / len(errors)
        return {
            "mae": round(sum(abs_error for _, abs_error in errors) / len(errors), 2),
            "rmse": round(math.sqrt(sum(error * error for error, _ in errors) / len(errors)), 2),
            "bias": round(mean_error, 2),
        }

    margin_abs = sorted(error[1] for error in calibration_margins)
    score_abs = sorted(error[1] for error in calibration_scores)
    margin_q90 = margin_abs[math.ceil(0.9 * len(margin_abs)) - 1]
    score_q90 = score_abs[math.ceil(0.9 * len(score_abs)) - 1]
    margin_coverage = sum(error <= margin_q90 for _, error in margins) / len(margins)
    score_coverage = sum(error <= score_q90 for _, error in scores) / len(scores)
    result = {
        "available": True,
        "train_games": len(train),
        "calibration_games": len(calibration_margins),
        "heldout_games": len(margins),
        "calibration_from_utc_date": calibration_from.isoformat(),
        "heldout_from_utc_date": test_from.isoformat(),
        "margin": metrics(margins),
        "total_points": metrics(totals[:len(margins)]),
        "per_team_score": metrics(scores),
        "heldout_uncertainty": {
            "method": "empirical 90th percentile absolute calibration-period error",
            "margin_abs_error_90": round(margin_q90, 2),
            "score_abs_error_90": round(score_q90, 2),
            "calibration_sample_games": len(calibration_margins),
            "test_coverage_margin": round(margin_coverage, 3),
            "test_coverage_per_team_score": round(score_coverage, 3),
            "coverage_is_calibrated": False,
        },
        "warning": (
            "Chronological historical holdout using current stored final-score revisions; "
            "not a full historical data-vintage replay. Empirical intervals are diagnostic, "
            "not guaranteed coverage or sportsbook-calibrated probabilities."
        ),
    }
    if include_research_residuals:
        result["_research_residuals"] = [-error for error, _ in calibration_margins]
    return result


def _research_probability(residuals: list[float], margin: float, boundary: float) -> dict | None:
    if not residuals:
        return None
    outcomes = [margin + boundary + error for error in residuals]
    n = len(outcomes)
    home = sum(value > 0 for value in outcomes) / n
    away = sum(value < 0 for value in outcomes) / n
    return {"home": home, "away": away, "push": sum(value == 0 for value in outcomes) / n}


def _team_history(games: list[dict], team: str) -> dict:
    appearances = []
    for game in games:
        if team == game["home_team"]:
            points_for, points_against, opponent = game["home_score"], game["away_score"], game["away_team"]
        elif team == game["away_team"]:
            points_for, points_against, opponent = game["away_score"], game["home_score"], game["home_team"]
        else:
            continue
        appearances.append((game, points_for, points_against, opponent))
    recent = appearances[-5:]
    wins = sum(points_for > against for _, points_for, against, _ in appearances)
    losses = sum(points_for < against for _, points_for, against, _ in appearances)
    ties = len(appearances) - wins - losses
    last5 = [f"{'W' if pf > pa else 'L' if pf < pa else 'T'} {pf}-{pa}" for _, pf, pa, _ in reversed(recent)]
    opponents = {opponent for _, _, _, opponent in appearances}
    opponent_margins = []
    for opponent in opponents:
        records = [
            (game["home_score"] - game["away_score"])
            * (1 if game["home_team"] == opponent else -1)
            for game in games
            if game["home_team"] == opponent or game["away_team"] == opponent
        ]
        if records:
            opponent_margins.append(sum(records) / len(records))
    return {
        "games": len(appearances),
        "record": f"{wins}-{losses}-{ties}",
        "last_five": last5,
        "last_five_net_points": sum(pf - pa for _, pf, pa, _ in recent),
        "average_opponent_historical_margin": round(sum(opponent_margins) / len(opponent_margins), 2)
        if opponent_margins else None,
    }


def build_gameday(raw: dict, *, as_of: datetime, budget: float) -> dict:
    game = raw["game"]
    kickoff = game["commence_time"]
    history = _valid_games(raw.get("history", []), min(as_of, kickoff))
    team_counts: dict[str, int] = {}
    for previous in history:
        for team in (previous["home_team"], previous["away_team"]):
            team_counts[team] = team_counts.get(team, 0) + 1
    training = [item for item in history if item["commence_time"] < kickoff]
    eligible_teams = sorted(team for team, count in team_counts.items() if count >= 5)
    evaluation = _evaluation(history, include_research_residuals=True)
    research_residuals = evaluation.pop("_research_residuals", [])
    enough_history = (
        len(training) >= MIN_TRAIN_GAMES
        and evaluation.get("available") is True
        and team_counts.get(game["home_team"], 0) >= 5
        and team_counts.get(game["away_team"], 0) >= 5
        and game["home_team"] in eligible_teams and game["away_team"] in eligible_teams
    )
    forecast = {
        "status": "insufficient_data",
        "message": (
            evaluation.get("reason")
            or "Insufficient historical games/team coverage for a defensible forecast."
        ),
        "method": "Ridge-regularized opponent-adjusted team-score model with home advantage.",
    }
    if enough_history:
        teams = sorted({team for item in training for team in (item["home_team"], item["away_team"])})
        coefficients = _fit(training, teams)
        predicted = _predict(game, teams, coefficients) if coefficients else None
        if predicted:
            home_prediction, away_prediction = predicted
            home_points = max(0, home_prediction)
            away_points = max(0, away_prediction)
            uncertainty = evaluation.get("heldout_uncertainty") if evaluation.get("available") else None
            forecast = {
                "status": "available",
                "method": "Ridge-regularized team offense/defense ratings, opponent-adjusted, with home advantage.",
                "training_games": len(training),
                "prediction": {
                    "home_points": round(home_points, 1),
                    "away_points": round(away_points, 1),
                    "home_margin": round(home_points - away_points, 1),
                    "total_points": round(home_points + away_points, 1),
                },
                "uncertainty": uncertainty,
                "probability": None,
                "probability_note": "No calibrated win probability is available; any research estimate is unvalidated.",
            }
            if len(research_residuals) >= MIN_RESEARCH_PROBABILITY_GAMES:
                forecast["research_probability"] = {
                    "status": "research_only",
                    "method": "Empirical chronological calibration-period margin residuals.",
                    "calibration_games": len(research_residuals),
                    "moneyline": _research_probability(
                        research_residuals, forecast["prediction"]["home_margin"], 0,
                    ),
                    "warning": (
                        "Unvalidated research estimate, not a calibrated probability. "
                        "Historical final-score revisions may not reflect their original availability."
                    ),
                }
    eligible_quotes = []
    for quote in raw.get("quotes", []):
        observed = quote.get("snapshot_timestamp")
        if (not isinstance(observed, datetime) or observed.tzinfo is None
                or observed > as_of or observed >= kickoff):
            continue
        eligible_quotes.append(quote)
    latest_quotes: dict[str, dict] = {}
    for quote in eligible_quotes:
        book = quote.get("bookmaker_key")
        if not isinstance(book, str) or not book:
            continue
        previous = latest_quotes.get(book)
        if previous is None or quote["snapshot_timestamp"] > previous["snapshot_timestamp"]:
            latest_quotes[book] = quote
    quotes = []
    for quote in latest_quotes.values():
        observed = quote.get("snapshot_timestamp")
        age_seconds = (as_of - observed).total_seconds() if isinstance(observed, datetime) else None
        fresh = age_seconds is not None and 0 <= age_seconds <= 15 * 60
        safe_quote = dict(quote)
        for field in ("home_spread", "away_spread"):
            safe_quote[field] = _finite_number(quote.get(field))
        for field in (
            "home_spread_price", "away_spread_price",
            "home_h2h_price", "away_h2h_price",
        ):
            if american_decimal(quote.get(field)) is None:
                safe_quote[field] = None
        quotes.append({
            **safe_quote,
            "freshness": "fresh" if fresh else "stale_or_unknown",
            "age_seconds": round(age_seconds) if age_seconds is not None else None,
            "executable": False,
            "warning": "Snapshot time is an observation, not an execution guarantee.",
            "model_home_spread_edge_points": (
                round(forecast["prediction"]["home_margin"] + safe_quote["home_spread"], 2)
                if forecast.get("prediction") and safe_quote["home_spread"] is not None
                else None
            ),
            "research_cover_probability": (
                _research_probability(
                    research_residuals,
                    forecast["prediction"]["home_margin"],
                    safe_quote["home_spread"],
                )
                if forecast.get("research_probability") and safe_quote["home_spread"] is not None
                else None
            ),
            "market_home_probability_no_vig": (
                round(
                    (1 / american_decimal(safe_quote["home_h2h_price"]))
                    / (1 / american_decimal(safe_quote["home_h2h_price"])
                       + 1 / american_decimal(safe_quote["away_h2h_price"])), 4
                )
                if safe_quote["home_h2h_price"] is not None
                and safe_quote["away_h2h_price"] is not None else None
            ),
        })
    game_date = kickoff.astimezone(UTC).date()
    eligible_injuries = []
    for signal in raw.get("injuries", []):
        observed = signal.get("observed_at")
        if not isinstance(observed, datetime) or observed.tzinfo is None or observed > as_of:
            continue
        published = signal.get("report_published_at")
        if published is not None and (
            not isinstance(published, datetime) or published.tzinfo is None or published > as_of
        ):
            continue
        if signal.get("review_status") != "approved" or signal.get("alias_review_status") != "auto_accepted":
            continue
        reviewed_at = signal.get("reviewed_at")
        alias_refreshed_at = signal.get("alias_refreshed_at")
        if (
            not isinstance(reviewed_at, datetime) or reviewed_at.tzinfo is None
            or reviewed_at > as_of
            or not isinstance(alias_refreshed_at, datetime)
            or alias_refreshed_at.tzinfo is None
            or alias_refreshed_at > as_of
        ):
            continue
        affected = signal.get("affected_game_date")
        if affected is not None:
            if affected != game_date and str(affected) != game_date.isoformat():
                continue
        elif observed < as_of - INJURY_LOOKBACK:
            continue
        if signal.get("document_is_current") is not True or signal.get("document_deleted_at") is not None:
            continue
        if signal.get("document_processing_status") in {"deleted", "deleting"}:
            continue
        eligible_injuries.append({
            key: value for key, value in signal.items()
            if key not in {
                "review_status", "alias_review_status", "document_is_current",
                "document_deleted_at", "document_processing_status", "reviewed_at",
                "alias_refreshed_at",
            }
        })
    candidates = scan_arbitrage(quotes, budget)
    warnings = [
        "Educational analysis only. No wagers are placed or orders executed.",
        "Odds timestamps describe observed snapshots; prices may move or be unavailable.",
        "Snapshots and score labels are separate; historical performance does not ensure future results.",
    ]
    if as_of >= kickoff:
        warnings.append(
            "Current analysis was computed after the conservative pregame cutoff; "
            "it is not a frozen pregame forecast and may include later score revisions."
        )
    if not evaluation.get("available"):
        warnings.append(evaluation.get("reason", "Chronological model evaluation is unavailable."))
    if any(item["freshness"] != "fresh" for item in quotes):
        warnings.append("One or more bookmaker quotes are stale or have unknown age.")
    return {
        "game": game,
        "as_of": as_of,
        "history": {
            "home": _team_history(history, game["home_team"]),
            "away": _team_history(history, game["away_team"]),
            "prior_games_used": len(history),
        },
        "forecast": forecast,
        "evaluation": evaluation,
        "quotes": quotes,
        "arbitrage_candidates": candidates,
        "injuries": eligible_injuries,
        "warnings": warnings,
        "injury_temporal_policy": (
            "Approved signals and accepted aliases observed by the exact as-of cutoff only. "
            "Explicitly dated signals apply only to that UTC game date; undated signals are "
            "limited to the preceding seven days and flagged. News is not a numerical model adjustment."
        ),
    }


class GamedaySqlRepository:
    """Bounded PostgreSQL reads in one read-only, repeatable-read transaction."""

    def __init__(self, database: Database) -> None:
        self.database = database

    def _cursor(self):
        connection = self.database.connect()
        cursor = None
        try:
            # Use explicit SQL instead of psycopg-only set_session; Cloud SQL
            # IAM connections use pg8000 while local DATABASE_URL uses psycopg2.
            connection.autocommit = True
            cursor = connection.cursor()
            cursor.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = '8s'")
            return connection, cursor
        except Exception:
            if cursor is not None:
                cursor.close()
            connection.close()
            raise

    def list_upcoming(self, *, as_of: datetime, limit: int, offset: int = 0) -> list[dict]:
        connection, cursor = self._cursor()
        try:
            cursor.execute(
                _VISIBLE_CONTESTS + " ORDER BY display_commence_time, game_id LIMIT %s OFFSET %s",
                (as_of, SPORT_KEY, limit, offset),
            )
            return [dict(zip(_GAME_FIELDS, row)) for row in cursor.fetchall()]
        finally:
            cursor.close()
            connection.rollback()
            connection.close()

    def quote_history(
        self, game_id: str, *, as_of: datetime, now: datetime, limit: int, offset: int,
    ) -> list[dict] | None:
        connection, cursor = self._cursor()
        try:
            cursor.execute(
                _VISIBLE_CONTESTS + " AND %s = ANY(source_game_ids)",
                (now, SPORT_KEY, game_id),
            )
            game = cursor.fetchone()
            if game is None:
                return None
            cursor.execute(
                """SELECT m.bookmaker_key, b.title, m.snapshot_timestamp,
                          m.home_spread, m.home_spread_price, m.away_spread,
                          m.away_spread_price, m.home_h2h_price, m.away_h2h_price,
                          m.snapshot_id
                   FROM market_intel.gameday_quote_history m
                   LEFT JOIN game_tracker.bookmakers b USING (bookmaker_key)
                   WHERE m.game_id = %s AND m.bookmaker_key IS NOT NULL
                     AND m.snapshot_timestamp <= %s AND m.snapshot_timestamp < m.commence_time
                     AND m.mapping_status IN ('exact', 'reconciled')
                   ORDER BY m.snapshot_timestamp DESC, m.snapshot_id DESC, m.bookmaker_key
                   LIMIT %s OFFSET %s""",
                (game[0], as_of, limit, offset),
            )
            fields = (
                "bookmaker_key", "bookmaker_title", "snapshot_timestamp",
                "home_spread", "home_spread_price", "away_spread", "away_spread_price",
                "home_h2h_price", "away_h2h_price", "snapshot_id",
            )
            quotes = []
            for row in cursor.fetchall():
                quote = dict(zip(fields, row))
                for field in ("home_spread", "away_spread"):
                    quote[field] = _finite_number(quote[field])
                for field in ("home_spread_price", "away_spread_price", "home_h2h_price", "away_h2h_price"):
                    if american_decimal(quote[field]) is None:
                        quote[field] = None
                quotes.append(quote)
            return quotes
        finally:
            cursor.close()
            connection.rollback()
            connection.close()

    def load_game(self, game_id: str, *, as_of: datetime) -> dict | None:
        connection, cursor = self._cursor()
        try:
            cursor.execute(
                _VISIBLE_CONTESTS + " AND %s = ANY(source_game_ids)",
                (as_of, SPORT_KEY, game_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            game = dict(zip(_GAME_FIELDS, row))
            cursor.execute(
                """SELECT g.game_id, g.commence_time, g.home_team, g.away_team,
                          g.home_score, g.away_score, g.completed, g.last_update,
                          g.canonical_contest_id, g.source_score_game_id, g.source_game_ids,
                          g.source_provenance, g.mapping_status, g.score_source_kickoff
                   FROM market_intel.contest_scores_at(%s) g
                   WHERE g.sport_key = %s AND g.commence_time < %s
                     AND g.last_update IS NOT NULL AND g.last_update <= %s
                     AND g.completed IS TRUE
                     AND g.home_score IS NOT NULL AND g.away_score IS NOT NULL
                     AND g.home_score >= 0 AND g.away_score >= 0
                   ORDER BY g.commence_time DESC, g.game_id DESC LIMIT 5000""",
                (as_of, SPORT_KEY, min(game["commence_time"], as_of), as_of),
            )
            history = [
                dict(zip(("game_id", "commence_time", "home_team", "away_team",
                          "home_score", "away_score", "completed", "score_last_update",
                          "canonical_contest_id", "source_score_game_id", "source_game_ids",
                          "source_provenance", "mapping_status", "score_source_kickoff"), result))
                for result in cursor.fetchall()
            ]
            cursor.execute(
                """SELECT DISTINCT ON (m.bookmaker_key)
                          m.bookmaker_key, b.title AS bookmaker_title, m.snapshot_timestamp,
                          m.home_spread, m.home_spread_price, m.away_spread,
                          m.away_spread_price, m.home_h2h_price, m.away_h2h_price,
                          m.snapshot_id, m.source_game_id, m.quote_source_kickoff, m.mapping_status
                   FROM market_intel.gameday_quote_history m
                   LEFT JOIN game_tracker.bookmakers b USING (bookmaker_key)
                   WHERE m.game_id = %s AND m.bookmaker_key IS NOT NULL
                     AND m.snapshot_timestamp <= %s
                     AND m.snapshot_timestamp < m.commence_time
                     AND m.mapping_status IN ('exact', 'reconciled')
                   ORDER BY m.bookmaker_key, m.snapshot_timestamp DESC, m.snapshot_id DESC""",
                (game["game_id"], as_of),
            )
            quotes = [
                dict(zip(("bookmaker_key", "bookmaker_title", "snapshot_timestamp",
                          "home_spread", "home_spread_price", "away_spread",
                          "away_spread_price", "home_h2h_price", "away_h2h_price",
                          "snapshot_id", "source_game_id", "quote_source_kickoff", "mapping_status"), result))
                for result in cursor.fetchall()
            ]
            cursor.execute(
                """SELECT i.signal_id, i.player_name, i.team_name, i.status_normalized,
                          i.claim_state, i.confidence, i.evidence_quote, i.observed_at,
                          i.report_published_at, i.affected_game_date, i.game_link_status,
                          d.title, COALESCE(d.canonical_url, d.source_url) AS source_url,
                          d.publisher, i.review_status, a.review_status AS alias_review_status,
                          i.reviewed_at, a.refreshed_at AS alias_refreshed_at,
                          d.is_current AS document_is_current, d.deleted_at AS document_deleted_at,
                          d.processing_status AS document_processing_status
                   FROM market_intel.injury_signals i
                   JOIN market_intel.news_documents d
                     ON d.document_id = i.document_id AND d.version = i.document_version
                   JOIN market_intel.team_name_lookup a
                     ON a.signal_team_name = btrim(i.team_name) AND a.review_status = 'auto_accepted'
                     AND a.candidate_rank = 1
                     AND a.refreshed_at <= %s
                   JOIN market_intel.game_team_embeddings e
                     ON e.team_id = a.game_team_id
                   WHERE e.team_name IN (%s, %s)
                     AND i.review_status = 'approved'
                     AND d.deleted_at IS NULL
                     AND d.processing_status NOT IN ('deleted', 'deleting')
                     AND d.is_current IS TRUE
                     AND i.observed_at <= %s
                     AND i.reviewed_at <= %s
                     AND (i.report_published_at IS NULL OR i.report_published_at <= %s)
                     AND (
                         i.affected_game_date = (%s::timestamptz AT TIME ZONE 'UTC')::date
                         OR (
                             i.affected_game_date IS NULL
                             AND i.observed_at >= %s::timestamptz - INTERVAL '7 days'
                         )
                     )
                   ORDER BY i.observed_at DESC, i.signal_id""",
                (as_of, game["home_team"], game["away_team"], as_of, as_of, as_of,
                 game["commence_time"], as_of),
            )
            injuries = [
                dict(zip(("signal_id", "player_name", "team_name", "status_normalized",
                          "claim_state", "confidence", "evidence_quote", "observed_at",
                          "report_published_at", "affected_game_date", "game_link_status",
                          "title", "source_url", "publisher", "review_status",
                          "alias_review_status", "reviewed_at", "alias_refreshed_at",
                          "document_is_current",
                          "document_deleted_at", "document_processing_status"), result))
                for result in cursor.fetchall()
            ]
            return {"game": game, "history": history, "quotes": quotes, "injuries": injuries}
        finally:
            cursor.close()
            connection.rollback()
            connection.close()
