"""Spread/moneyline lookup via the CFBD /lines endpoint (no sportsbook scraping)."""
import datetime as dt
import os

import requests

CFBD_API_KEY = os.getenv("CFBD_API_KEY")
PREFERRED = ["DraftKings", "FanDuel"]   # providers to prefer, in order


def _provider_rank(name: str | None) -> int:
    for i, p in enumerate(PREFERRED):
        if p.lower() in (name or "").lower():
            return i
    return len(PREFERRED)


def fetch_odds(home: str, away: str, season: int) -> dict | None:
    r = requests.get(
        "https://api.collegefootballdata.com/lines",
        headers={"Authorization": f"Bearer {CFBD_API_KEY}", "accept": "application/json"},
        params={"year": season, "team": home},
        timeout=20,
    )
    r.raise_for_status()

    games = [
        g for g in r.json()
        if (g.get("homeTeam") or "").casefold() == home.casefold()
        and (g.get("awayTeam") or "").casefold() == away.casefold()
    ]
    if not games:
        return None
    game = games[-1]

    lines = [l for l in game.get("lines", []) if l.get("spread") is not None]
    if not lines:
        return None
    # Prefer providers that list both moneylines, then DraftKings/FanDuel
    lines.sort(key=lambda l: (
        l.get("homeMoneyline") is None or l.get("awayMoneyline") is None,
        _provider_rank(l.get("provider")),
    ))
    b = lines[0]
    return {
        "provider": b.get("provider"),
        "as_of": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "home_spread": float(b["spread"]),            # negative = home favored (verify via formatted_spread)
        "formatted_spread": b.get("formattedSpread"),
        "home_moneyline": b.get("homeMoneyline"),     # may be None
        "away_moneyline": b.get("awayMoneyline"),     # may be None
        "over_under": b.get("overUnder"),
        "game_start": game.get("startDate"),
        "game_id": game.get("id"),
    }
