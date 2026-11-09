"""Locking a week's plan before kickoff and grading it afterwards.
A locked plan is never changed; results are recomputed whenever new scores arrive."""
import datetime as dt
import re
from statistics import mean

from . import config
from .betting import implied_prob, ml_to_decimal


def week_dir(season: int, week: int) -> str:
    return f"weeks/{season}/week-{week:02d}"


def locked_weeks(paths: list[str]) -> list[int]:
    """Week numbers that have a plan.json among the stored paths."""
    return sorted(int(m.group(1)) for p in paths if (m := re.search(r"week-(\d+)/plan\.json$", p)))


def _kicked_off(game: dict, now: dt.datetime) -> bool:
    s = game.get("start_date")
    return s is not None and dt.datetime.fromisoformat(s.replace("Z", "+00:00")) <= now


def build_plan(week: dict, allocation: dict, now: dt.datetime, data_version: dict | None) -> dict:
    """The snapshot to lock: every game's prediction and line, plus the stakes.
    Games that already kicked off are dropped, so the record only counts bets made in time."""
    started = {g["game_id"] for g in week["games"] if _kicked_off(g, now)}
    bets = [b for b in allocation["bets"] if b["game_id"] not in started]
    return {
        "season": week["season"],
        "week": week["week"],
        "locked_at": now.isoformat(timespec="seconds"),
        "model_settings": {
            "MARGIN_SD": config.MARGIN_SD,
            "HOME_FIELD_PTS": config.HOME_FIELD_PTS,
            "MODEL_WEIGHT": config.MODEL_WEIGHT,
            "SPREAD_PRICE": config.SPREAD_PRICE,
        },
        "data_version": data_version,
        "bankroll": allocation["bankroll"],
        "allocation_settings": allocation["settings"],
        "total_staked": sum(b["stake"] for b in bets),
        "bets": bets,
        "excluded_started": sorted(started),
        "games": [g for g in week["games"] if g["game_id"] not in started],
    }


def _final(game: dict | None) -> bool:
    return bool(game and game.get("completed") and game.get("home_points") is not None)


def _result(market: str, pick: str, line: float | None, game: dict) -> str:
    """'win', 'loss' or 'push' for a bet on `pick`, from the final score."""
    home_margin = game["home_points"] - game["away_points"]
    margin = home_margin if pick == game["home_team"] else -home_margin
    if market == "spread":
        margin += line
    return "win" if margin > 0 else "loss" if margin < 0 else "push"


def _closing_line_value(bet: dict, game: dict) -> float | None:
    """How much better the locked number was than the closing line (positive = better).
    Spreads are in points; moneylines in win-probability points. CFBD's line after the
    game is the last one posted, i.e. the closing line."""
    odds = game.get("odds")
    if not odds:
        return None
    is_home = bet["pick"] == game["home_team"]
    if bet["market"] == "spread":
        close = odds["home_spread"] if is_home else -odds["home_spread"]
        return round(bet["line"] - close, 1)
    close = odds.get("home_moneyline" if is_home else "away_moneyline")
    return None if close is None else round(implied_prob(close) - implied_prob(bet["price"]), 3)


def _bet_stats(bets: list[dict]) -> dict:
    settled = [b for b in bets if b["result"] != "pending"]
    staked = sum(b["stake"] for b in settled)
    profit = round(sum(b["profit"] for b in settled), 2)
    clv = [b["closing_line_value"] for b in settled if b["closing_line_value"] is not None]
    return {
        "record": {r: sum(b["result"] == r for b in bets) for r in ("win", "loss", "push", "pending")},
        "staked": staked,                                    # settled bets only
        "pending_staked": sum(b["stake"] for b in bets if b["result"] == "pending"),
        "profit": profit,
        "roi": round(profit / staked, 3) if staked else None,
        "beat_closing_line_pct": round(sum(c > 0 for c in clv) / len(clv), 3) if clv else None,
    }


def _model_stats(checks: list[dict]) -> dict:
    """The model on every graded game, bet or not, next to the market's own prediction."""
    ats = [c["model_ats"] for c in checks if c["model_ats"] != "push"]
    return {
        "games": len(checks),
        "model_mae": round(mean(c["model_error"] for c in checks), 1) if checks else None,
        "market_mae": round(mean(c["market_error"] for c in checks), 1) if checks else None,
        "ats_win_pct": round(ats.count("win") / len(ats), 3) if ats else None,
    }


def grade(plan: dict, final_games: list[dict], now: dt.datetime) -> dict:
    final = {g["game_id"]: g for g in final_games}
    bets = []
    for b in plan["bets"]:
        g = final.get(b["game_id"])
        if not _final(g):
            bets.append({**b, "result": "pending", "profit": None, "closing_line_value": None})
            continue
        result = _result(b["market"], b["pick"], b["line"], g)
        profit = {"win": round(b["stake"] * (ml_to_decimal(b["price"]) - 1), 2), "loss": -b["stake"], "push": 0}[result]
        bets.append({**b, "result": result, "profit": profit, "closing_line_value": _closing_line_value(b, g)})

    checks, pending_games = [], 0
    for g in plan["games"]:
        a, f = g.get("betting_analysis"), final.get(g["game_id"])
        if a is None:
            continue
        if not _final(f):
            pending_games += 1
            continue
        sp = a["spread"]
        actual = f["home_points"] - f["away_points"]
        checks.append({
            "game_id": g["game_id"],
            "actual_margin_home": actual,
            "model_error": round(abs(a["predicted_margin_home"] - actual), 1),
            "market_error": round(abs(-sp["home_spread"] - actual), 1),   # the market predicts -spread
            "model_ats": _result("spread", sp["pick"], sp["pick_line"], f),
        })

    stats = _bet_stats(bets)
    return {
        "season": plan["season"],
        "week": plan["week"],
        "graded_at": now.isoformat(timespec="seconds"),
        "complete": stats["record"]["pending"] == 0 and pending_games == 0,
        **stats,
        "model": _model_stats(checks),
        "bets": bets,
        "games": checks,
    }


def season_summary(season: int, plans: dict[int, dict], results: dict[int, dict]) -> dict:
    """One row per locked week, plus season totals over everything graded so far."""
    weeks = []
    for week in sorted(plans):
        r = results.get(week)
        if r is None:
            weeks.append({"week": week, "graded": False, "bets": len(plans[week]["bets"]),
                          "total_staked": plans[week]["total_staked"]})
        else:
            weeks.append({"week": week, "graded": True, "complete": r["complete"],
                          **_bet_stats(r["bets"]), "model": r["model"]})
    graded = list(results.values())
    return {
        "season": season,
        "weeks": weeks,
        "totals": {
            **_bet_stats([b for r in graded for b in r["bets"]]),
            "model": _model_stats([c for r in graded for c in r["games"]]),
        },
    }
