"""The script looks up spread/moneyline information in CFBD"""
import datetime as dt
import logging
import os
import re

from cfbd import cfbd_get

log = logging.getLogger("etl_worker")

CFBD_API_KEY = os.getenv("CFBD_API_KEY")
CFBD_URL = "https://api.collegefootballdata.com"
PREFERRED = ["DraftKings", "FanDuel"]   # providers to prefer, in order


def _get(path: str, **params) -> list[dict]:
    headers = {"Authorization": f"Bearer {CFBD_API_KEY}", "accept": "application/json"}
    r = cfbd_get(f"{CFBD_URL}{path}", headers, params)
    r.raise_for_status()
    return r.json()


def _provider_rank(name: str | None) -> int:
    for i, p in enumerate(PREFERRED):
        if p.lower() in (name or "").lower():
            return i
    return len(PREFERRED)


def _best_line(game: dict) -> dict | None:
    """Pick one sportsbook line for a CFBD /lines game record."""
    lines = [ln for ln in game.get("lines", []) if ln.get("spread") is not None]
    if not lines:
        return None
    # Prefer providers that list both moneylines, then DraftKings/FanDuel
    lines.sort(key=lambda ln: (
        ln.get("homeMoneyline") is None or ln.get("awayMoneyline") is None,
        _provider_rank(ln.get("provider")),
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


def fetch_odds(home: str, away: str, season: int) -> dict | None:
    games = [
        g for g in _get("/lines", year=season, team=home)
        if (g.get("homeTeam") or "").casefold() == home.casefold()
        and (g.get("awayTeam") or "").casefold() == away.casefold()
    ]
    if not games:
        return None
    game = games[-1]
    line = _best_line(game)
    if line is None:
        return None
    # /lines doesn't say where the game is played, and neutral sites get no home-field points
    info = _get("/games", year=season, id=game["id"])
    line["neutral_site"] = bool(info and info[0].get("neutralSite"))
    return line


def _parse_date(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def current_week(season: int, now: dt.datetime | None = None) -> int | None:
    """The first regular-season week whose window hasn't ended yet."""
    now = now or dt.datetime.now(dt.timezone.utc)
    weeks = sorted(
        (w for w in _get("/calendar", year=season) if w.get("seasonType") == "regular"),
        key=lambda w: w["week"],
    )
    for w in weeks:
        if _parse_date(w["endDate"]) >= now:
            return w["week"]
    return None


def all_kicked_off(games: list[dict], now: dt.datetime | None = None) -> bool:
    """True when every game in a slate is final or has started. CFBD's week window runs into
    Monday, so on a Saturday night or Sunday the "current" week can have nothing left to bet."""
    now = now or dt.datetime.now(dt.timezone.utc)
    return bool(games) and all(
        g.get("completed") or (g.get("start_date") is not None and _parse_date(g["start_date"]) <= now)
        for g in games
    )


HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_team_colors: dict[int, dict[str, list[str]]] = {}     # season -> {school: [primary, alternate]}


def team_colors(season: int, *, strict: bool = False) -> dict[str, list[str]]:
    """Each FBS team's [primary, alternate] colors (#rrggbb) from CFBD, for the helmets on the web
    page. Fetched once per season. Purely cosmetic, so a failed lookup returns {} (and is retried
    next time) rather than failing the slate."""
    if season not in _team_colors:
        try:
            teams = _get("/teams/fbs", year=season)
        except Exception as e:      # CFBD down, a bad key, an unexpected reply
            log.warning("team colors unavailable for %s: %s", season, e)
            if strict:
                raise
            return {}
        colors = {}
        for t in teams:
            primary, alternate = t.get("color"), t.get("alternateColor")
            if t.get("school") and isinstance(primary, str) and HEX_COLOR.match(primary):
                ok_alt = isinstance(alternate, str) and HEX_COLOR.match(alternate)
                colors[t["school"]] = [primary.lower(), (alternate if ok_alt else primary).lower()]
        if strict and not colors:
            raise ValueError("CFBD returned no usable team colors")
        _team_colors[season] = colors
    if strict and not _team_colors[season]:
        del _team_colors[season]
        raise ValueError("CFBD returned no usable team colors")
    return _team_colors[season]


def fetch_slate(season: int, week: int) -> list[dict]:
    """Every FBS-vs-FBS game in one regular-season week, with its best available line and each
    team's colors ([primary, alternate], or None when unknown)."""
    games = _get("/games", year=season, week=week, seasonType="regular", classification="fbs")
    lines = {g["id"]: _best_line(g) for g in _get("/lines", year=season, week=week, seasonType="regular")}
    colors = team_colors(season)
    return [
        {
            "game_id": g["id"],
            "home_team": g["homeTeam"],
            "away_team": g["awayTeam"],
            "start_date": g.get("startDate"),
            "neutral_site": g.get("neutralSite", False),
            # "completed": g.get("completed", False),
            # "odds": lines.get(g["id"]),     # None when no book has posted a spread
            "completed": g.get("completed", False),
            "home_points": g.get("homePoints"),    # None until the game is played
            "away_points": g.get("awayPoints"),
            "odds": lines.get(g["id"]),     # None when no book has posted a spread; after kickoff, the closing line
            "home_colors": colors.get(g["homeTeam"]),
            "away_colors": colors.get(g["awayTeam"]),
        }
        for g in games
        if g.get("homeClassification") == "fbs" and g.get("awayClassification") == "fbs"
    ]
