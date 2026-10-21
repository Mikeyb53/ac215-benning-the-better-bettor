import argparse
import hashlib
import json
import logging
import os
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus

import psycopg2
import requests
from psycopg2.extras import execute_values
from .observability import record_metrics, record_response

API_URL = "https://api.the-odds-api.com/v4/historical/sports/americanfootball_ncaaf/odds"
SPORT = "americanfootball_ncaaf"
SPORT_GROUP = "American Football"
SPORT_TITLE = "NCAAF"
REGIONS = "us"
MARKETS = "spreads,h2h"
REQUEST_TIMEOUT_SECONDS = 30

logger = logging.getLogger(__name__)

DEFAULT_SECRETS_FILE = (
    Path(__file__).resolve().parents[3].parent
    / "secrets"
    / "ac215-l3d-labs-better-bettor.json"
)


def _api_error_detail(response: requests.Response, api_key: str) -> str:
    try:
        body = response.json()
    except requests.exceptions.JSONDecodeError:
        body = None

    if isinstance(body, dict):
        detail = body.get("message") or body.get("error")
    else:
        detail = None
    if not isinstance(detail, str) or not detail.strip():
        detail = response.text.strip()

    for key_form in {api_key, quote(api_key, safe=""), quote_plus(api_key)}:
        if key_form:
            detail = detail.replace(key_form, "[redacted]")
    detail = " ".join(detail.split())
    return detail[:500] if detail else "no error details returned"


def _get_api_key() -> str:
    api_key = os.getenv("ODDS_API_KEY")
    if api_key:
        return api_key

    secrets_file = Path(os.getenv("ODDS_SECRETS_FILE", DEFAULT_SECRETS_FILE))
    try:
        credentials = json.loads(secrets_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(
            "ODDS_API_KEY is not set and the Odds API secrets JSON was not found. "
            "Set ODDS_API_KEY or ODDS_SECRETS_FILE."
        ) from None

    if not isinstance(credentials, dict):
        raise ValueError(f"Odds API secrets file must contain a JSON object: {secrets_file}")
    api_key = credentials.get("the_odds_api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError(
            f"Odds API secrets file does not contain a valid 'the_odds_api_key': "
            f"{secrets_file}"
        )
    return api_key


def generate_game_id(home_team: str, away_team: str, commence_time: str) -> str:
    raw_str = f"{home_team}_{away_team}_{commence_time}"
    return hashlib.sha256(raw_str.encode("utf-8")).hexdigest()[:16]


def fetch_and_store_historical_odds(iso_timestamp: str) -> None:
    """Fetch a historical odds snapshot and store it in the game_tracker schema."""
    api_key = _get_api_key()
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")

    params = {
        "api_key": api_key,
        "regions": REGIONS,
        "markets": MARKETS,
        "oddsFormat": "american",
        "dateFormat": "iso",
        "date": _normalize_snapshot_timestamp(iso_timestamp),
    }
    try:
        response = requests.get(API_URL, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.RequestException:
        raise RuntimeError("The Odds API request failed before receiving a response.") from None
    record_response(response)
    if not response.ok:
        detail = _api_error_detail(response, api_key)
        raise RuntimeError(
            f"The Odds API request failed with HTTP {response.status_code}: {detail}"
        )

    payload = response.json()
    snapshot_time = payload.get("timestamp")
    games_data = payload.get("data", [])
    if not snapshot_time:
        raise ValueError("The Odds API response did not include a snapshot timestamp.")
    if not isinstance(games_data, list):
        raise ValueError("The Odds API response field 'data' must be a list.")
    record_metrics(
        records_received=len(games_data),
        requested_snapshot=params["date"],
        returned_snapshot=snapshot_time,
        api_fetched_at=datetime.now(timezone.utc).isoformat(),
    )

    games_records = []
    snapshot_records = []
    bookmaker_records: dict[str, str] = {}

    for game in games_data:
        game_id = generate_game_id(
            game["home_team"], game["away_team"], game["commence_time"]
        )
        games_records.append(
            (
                game_id,
                SPORT,
                game["home_team"],
                game["away_team"],
                game["commence_time"],
            )
        )

        for book in game.get("bookmakers", []):
            bookmaker_key = book["key"]
            bookmaker_records[bookmaker_key] = book.get("title", bookmaker_key)
            home_spread = home_spread_price = None
            away_spread = away_spread_price = None
            home_h2h = away_h2h = None

            for market in book.get("markets", []):
                if market["key"] == "spreads":
                    for outcome in market["outcomes"]:
                        if outcome["name"] == game["home_team"]:
                            home_spread = outcome.get("point")
                            home_spread_price = outcome.get("price")
                        elif outcome["name"] == game["away_team"]:
                            away_spread = outcome.get("point")
                            away_spread_price = outcome.get("price")
                elif market["key"] == "h2h":
                    for outcome in market["outcomes"]:
                        if outcome["name"] == game["home_team"]:
                            home_h2h = outcome.get("price")
                        elif outcome["name"] == game["away_team"]:
                            away_h2h = outcome.get("price")

            snapshot_records.append(
                (
                    game_id,
                    bookmaker_key,
                    snapshot_time,
                    home_spread,
                    home_spread_price,
                    away_spread,
                    away_spread_price,
                    home_h2h,
                    away_h2h,
                )
            )

    games_written = snapshots_written = 0
    with closing(psycopg2.connect(database_url)) as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO game_tracker.sports (sport_key, group_name, title)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (sport_key) DO NOTHING;
                    """,
                    (SPORT, SPORT_GROUP, SPORT_TITLE),
                )
                if bookmaker_records:
                    execute_values(
                        cursor,
                        """
                        INSERT INTO game_tracker.bookmakers (bookmaker_key, title)
                        VALUES %s
                        ON CONFLICT (bookmaker_key)
                        DO UPDATE SET title = EXCLUDED.title;
                        """,
                        list(bookmaker_records.items()),
                    )
                if games_records:
                    games_written = len(execute_values(
                        cursor,
                        """
                        INSERT INTO game_tracker.games (
                            game_id, sport_key, home_team, away_team, commence_time
                        ) VALUES %s
                        ON CONFLICT (game_id) DO NOTHING RETURNING game_id;
                        """,
                        games_records,
                        fetch=True,
                    ))
                if snapshot_records:
                    snapshots_written = len(execute_values(
                        cursor,
                        """
                        INSERT INTO game_tracker.market_snapshots (
                            game_id, bookmaker_key, snapshot_timestamp,
                            home_spread, home_spread_price, away_spread,
                            away_spread_price, home_h2h_price, away_h2h_price
                        ) VALUES %s
                        ON CONFLICT DO NOTHING RETURNING snapshot_id;
                        """,
                        snapshot_records,
                        fetch=True,
                    ))

    record_metrics(
        games_written=games_written, snapshots_written=snapshots_written,
        write_committed_at=datetime.now(timezone.utc).isoformat(),
    )
    logger.info(
        "Ingested %d odds rows for snapshot %s.",
        len(snapshot_records),
        snapshot_time,
    )


def _parse_snapshot_timestamp(value: str) -> str:
    try:
        return _normalize_snapshot_timestamp(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _normalize_snapshot_timestamp(value: str) -> str:
    try:
        timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(
            "timestamp must be ISO 8601, for example 2025-11-01T12:00:00Z"
        ) from error
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError(
            "timestamp must include a timezone, for example Z or +00:00"
        )
    utc_timestamp = timestamp.astimezone(timezone.utc)
    return utc_timestamp.isoformat().replace("+00:00", "Z")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch and store historical NCAAF odds for one timestamp."
    )
    parser.add_argument(
        "timestamp",
        type=_parse_snapshot_timestamp,
        help="Timezone-aware ISO 8601 timestamp, e.g. 2025-11-01T12:00:00Z",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    fetch_and_store_historical_odds(args.timestamp)


if __name__ == "__main__":
    main()
