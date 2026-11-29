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


def expected_value(p: float, price: float) -> float:
    """Expected profit per $1 staked at American odds `price` with win probability p."""
    return p * (ml_to_decimal(price) - 1) - (1 - p)


def blended_prob(p_model: float, p_market: float) -> float:
    """Shrink the model toward the market: lines are sharp, so trust the model only partway."""
    return config.MODEL_WEIGHT * p_model + (1 - config.MODEL_WEIGHT) * p_market


def shown_scores(home: str, away: str, pred: dict, neutral_site: bool = False) -> dict:
    """The scores and 50% ranges as the app shows them. The regression has no home/away feature, so
    half the home-field points go to the home team and half come off the away team: the shown scores
    then differ by exactly `predicted_margin_home`, and their total is still the model's."""
    half = 0.0 if neutral_site else config.HOME_FIELD_PTS / 2
    def shift(xs, d):
        return [round(x + d, 1) for x in xs] if xs else None
    return {
        "predicted_score": {home: round(pred["home_score"] + half, 1), away: round(pred["away_score"] - half, 1)},
        "predicted_range_50": {home: shift(pred.get("home_range_50"), half),
                               away: shift(pred.get("away_range_50"), -half)},
    }


def analyze(home: str, away: str, pred: dict, odds: dict, neutral_site: bool = False) -> dict:
    hfa = 0.0 if neutral_site else config.HOME_FIELD_PTS
    margin = pred["home_score"] - pred["away_score"] + hfa   # + means home wins
    spread = odds["home_spread"]                              # e.g. -3.5 = home favored by 3.5
    spread_edge = margin + spread                             # + means home covers
    spread_pick = home if spread_edge > 0 else away
    cover_prob = blended_prob(model_win_prob(abs(spread_edge)), 0.5)   # market prices each side at 50%
    p_home = model_win_prob(margin)

    result = {
        "predicted_margin_home": round(margin, 1),
        "home_field_pts": hfa,
        "margin_sd": config.MARGIN_SD,    # spread of the normal margin curve behind the win chances
        "predicted_total": round(pred["home_score"] + pred["away_score"], 1),
        "spread": {
            "home_spread": spread,
            "edge_points": round(abs(spread_edge), 1),
            "pick": spread_pick,
            "pick_line": spread if spread_pick == home else -spread,
            "cover_prob": round(cover_prob, 3),
            "expected_value_per_$1": round(expected_value(cover_prob, config.SPREAD_PRICE), 3),
        },
        "model_home_win_prob": round(p_home, 3),
        "moneyline": None,
    }

    hm, am = odds.get("home_moneyline"), odds.get("away_moneyline")
    if hm is not None and am is not None:
        mkt_home, mkt_away = no_vig_probs(hm, am)
        p_h = blended_prob(p_home, mkt_home)
        ev_home, ev_away = expected_value(p_h, hm), expected_value(1 - p_h, am)
        if ev_home >= ev_away:
            ml_pick, ml_price, ml_prob, ml_ev = home, hm, p_h, ev_home
        else:
            ml_pick, ml_price, ml_prob, ml_ev = away, am, 1 - p_h, ev_away
        result["moneyline"] = {
            "market_home_win_prob_no_vig": round(mkt_home, 3),
            "market_away_win_prob_no_vig": round(mkt_away, 3),
            "pick": ml_pick,
            "price": ml_price,
            "win_prob": round(ml_prob, 3),
            "expected_value_per_$1": round(ml_ev, 3),
        }
    return result


MIN_EDGE_PTS = 1.5   # below this, treat the spread edge as noise
MIN_EV = 0.02        # below this, treat the moneyline EV as noise
BIG_EDGE_PTS = 4.0   # above this, be suspicious of the model
CAUTION_EDGE_PTS = 7.0   # weekly board flags model/market gaps of a touchdown or more
ML_PRICE_LIMIT = 250     # weekly board skips moneylines beyond +/-250, where the normal-margin model is least reliable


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


def best_bet(analysis: dict) -> dict:
    """The higher-EV of a game's spread pick and moneyline pick (if priced within ML_PRICE_LIMIT)."""
    sp, ml = analysis["spread"], analysis["moneyline"]
    if ml and abs(ml["price"]) > ML_PRICE_LIMIT:
        ml = None
    bets = [{
        "market": "spread",
        "pick": sp["pick"],
        "line": sp["pick_line"],
        "price": config.SPREAD_PRICE,
        "win_prob": sp["cover_prob"],
        "expected_value_per_$1": sp["expected_value_per_$1"],
    }]
    if ml:
        bets.append({
            "market": "moneyline",
            "pick": ml["pick"],
            "line": None,
            "price": ml["price"],
            "win_prob": ml["win_prob"],
            "expected_value_per_$1": ml["expected_value_per_$1"],
        })
    return max(bets, key=lambda b: b["expected_value_per_$1"])


def rank_opportunities(games: list[dict]) -> list[dict]:
    """One bet per game not yet played, keeping EV >= MIN_EV, best first.
    Only one bet per game, so a spread and moneyline on the same team never stack.
    Caution games (model and market far apart, often missing news like injuries)
    sort after all the others."""
    ranked = []
    for g in games:
        a = g.get("betting_analysis")
        if a is None or g.get("completed"):
            continue
        bet = best_bet(a)
        if bet["expected_value_per_$1"] < MIN_EV:
            continue
        edge = a["spread"]["edge_points"]
        ranked.append({
            "game_id": g["game_id"],
            "home_team": g["home_team"],
            "away_team": g["away_team"],
            "matchup": f'{g["away_team"]} {"vs" if g.get("neutral_site") else "at"} {g["home_team"]}',
            "start_date": g.get("start_date"),
            **bet,
            "edge_points": edge,
            "caution": edge >= CAUTION_EDGE_PTS,
        })
    ranked.sort(key=lambda b: (b["caution"], -b["expected_value_per_$1"]))
    for i, b in enumerate(ranked, 1):
        b["rank"] = i
    return ranked
