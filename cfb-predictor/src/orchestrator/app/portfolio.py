"""Turns the week's ranked opportunities into suggested stakes: fractional Kelly with caps.
Like betting.py, this is deterministic math the LLM never computes."""
import math
import random

from .betting import ml_to_decimal

MIN_STAKE = 1.0      # drop suggested stakes under $1
SIMULATIONS = 5000   # simulated weeks used to describe the range of outcomes


def full_kelly(p: float, price: float) -> float:
    """Kelly fraction of bankroll for one bet: (b*p - q) / b, never negative."""
    b = ml_to_decimal(price) - 1
    return max(0.0, (b * p - (1 - p)) / b)


def simulate(bets: list[dict], n: int = SIMULATIONS, seed: int = 0) -> dict:
    """Play the week n times, treating each bet as an independent win/loss."""
    rng = random.Random(seed)     # fixed seed: the same bets always give the same summary
    results = sorted(
        sum(b["to_win"] if rng.random() < b["win_prob"] else -b["stake"] for b in bets)
        for _ in range(n)
    )
    return {
        "prob_losing_week": round(sum(r < 0 for r in results) / n, 3),
        "profit_10th_percentile": round(results[n // 10], 2),
        "profit_90th_percentile": round(results[9 * n // 10], 2),
    }


def allocate(opportunities: list[dict], bankroll: float, kelly_multiplier: float = 0.25,
             max_bet_pct: float = 0.03, max_total_pct: float = 0.15,
             include_caution: bool = False) -> dict:
    """Stake = kelly_multiplier x full Kelly, capped at max_bet_pct of the bankroll per bet.
    If the week's stakes add up to more than max_total_pct, scale them all down evenly."""
    picks = []
    for o in opportunities:
        if o.get("caution") and not include_caution:
            continue
        f = min(kelly_multiplier * full_kelly(o["win_prob"], o["price"]), max_bet_pct)
        if f > 0:
            picks.append((o, f))

    total = sum(f for _, f in picks)
    scale = min(1.0, max_total_pct / total) if total else 1.0
    bets = []
    for o, f in picks:
        # Whole dollars, rounded down so a stake never exceeds its caps (1e-9 absorbs float error)
        stake = math.floor(bankroll * f * scale + 1e-9)
        if stake < MIN_STAKE:
            continue
        bets.append({
            **o,
            "stake": stake,
            "to_win": round(stake * (ml_to_decimal(o["price"]) - 1), 2),
            "expected_profit": round(stake * o["expected_value_per_$1"], 2),
        })

    staked = sum(b["stake"] for b in bets)
    return {
        "bankroll": bankroll,
        "settings": {"kelly_multiplier": kelly_multiplier, "max_bet_pct": max_bet_pct,
                     "max_total_pct": max_total_pct, "include_caution": include_caution},
        "bets": bets,
        "kelly_total_pct": round(total, 3),   # what the capped Kelly stakes added up to before scaling
        "total_staked": staked,
        "pct_of_bankroll": round(staked / bankroll, 3),
        "expected_profit": round(sum(b["expected_profit"] for b in bets), 2),
        **(simulate(bets) if bets else {}),
    }
