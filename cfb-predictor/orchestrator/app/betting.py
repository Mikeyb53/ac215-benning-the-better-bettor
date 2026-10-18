"""Deterministic betting math. The LLM narrates these numbers; but never computes them."""
import math
from . import config


def implied_prob(ml: float) -> float:
    return -ml / (-ml + 100) if ml < 0 else 100 / (ml + 100)


def no_vig_probs(home_ml: float, away_ml: float) -> tuple[float, float]:
    h, a = implied_prob(home_ml), implied_prob(away_ml)
    total = h + a
    return h / total, a / total


def model_win_prob(margin: float) -> float:
    """P(home wins) assuming final margin ~ Normal(predicted margin, MARGIN_SD)."""
    return 0.5 * (1 + math.erf(margin / (config.MARGIN_SD * math.sqrt(2))))


def ml_to_decimal(ml: float) -> float:
    return 1 + (ml / 100 if ml > 0 else 100 / -ml)


def analyze(home: str, away: str, pred: dict, odds: dict) -> dict:
    margin = pred["home_score"] - pred["away_score"]          # + means home wins
    spread = odds["home_spread"]                              # e.g. -3.5 = home favored by 3.5
    spread_edge = margin + spread                             # + means home covers
    spread_pick = home if spread_edge > 0 else away
    p_home = model_win_prob(margin)

    result = {
        "predicted_margin_home": round(margin, 1),
        "predicted_total": round(pred["home_score"] + pred["away_score"], 1),
        "spread": {"home_spread": spread, "edge_points": round(abs(spread_edge), 1), "pick": spread_pick},
        "model_home_win_prob": round(p_home, 3),
        "moneyline": None,
    }

    hm, am = odds.get("home_moneyline"), odds.get("away_moneyline")
    if hm is not None and am is not None:
        mkt_home, mkt_away = no_vig_probs(hm, am)
        ev_home = p_home * (ml_to_decimal(hm) - 1) - (1 - p_home)
        ev_away = (1 - p_home) * (ml_to_decimal(am) - 1) - p_home
        ml_pick, ml_ev = (home, ev_home) if ev_home >= ev_away else (away, ev_away)
        result["moneyline"] = {
            "market_home_win_prob_no_vig": round(mkt_home, 3),
            "market_away_win_prob_no_vig": round(mkt_away, 3),
            "pick": ml_pick,
            "expected_value_per_$1": round(ml_ev, 3),
        }
    return result


MIN_EDGE_PTS = 1.5   # below this, treat the spread edge as noise
MIN_EV = 0.02        # below this, treat the moneyline EV as noise
BIG_EDGE_PTS = 4.0   # above this, be suspicious of the model


def guidance_topics(analysis: dict) -> list[str]:
    edge = analysis["spread"]["edge_points"]
    ml = analysis.get("moneyline")
    ev = ml["expected_value_per_$1"] if ml else None
    has_ev = ev is not None and ev >= MIN_EV

    topics = ["disclaimer", "responsible_gambling", "model_edge"]
    if edge < MIN_EDGE_PTS and not has_ev:
        topics += ["passing", "vig"]
    else:
        topics += ["variance"]
        if has_ev:
            topics += ["expected_value", "kelly_criterion"]
        if edge >= BIG_EDGE_PTS:
            topics += ["cfb_specifics"]
    return topics
