import argparse
import logging
import os
import re
from contextlib import closing
from datetime import datetime, timedelta, timezone

import psycopg2
import requests
from psycopg2.extras import execute_values
from .observability import record_metrics, record_response

from .odds_ingestion import (
    REQUEST_TIMEOUT_SECONDS,
    SPORT,
    SPORT_GROUP,
    SPORT_TITLE,
    _api_error_detail,
    generate_game_id,
)

API_URL = f"https://api.the-odds-api.com/v4/sports/{SPORT}/scores/"
DEFAULT_DAYS_FROM = 3
MAX_DAYS_FROM = 3
CFBD_API_URL = "https://api.collegefootballdata.com"
logger = logging.getLogger(__name__)


def fetch_and_store_scores(days_from: int = DEFAULT_DAYS_FROM) -> None:
    """Fetch recent NCAAF scores and store them in the game_tracker schema."""
    if not isinstance(days_from, int) or isinstance(days_from, bool):
        raise ValueError("days_from must be an integer from 1 to 3.")
    if not 1 <= days_from <= MAX_DAYS_FROM:
        raise ValueError("days_from must be an integer from 1 to 3.")

    api_key = os.getenv("ODDS_API_KEY")
    database_url = os.getenv("DATABASE_URL")
    if not api_key:
        raise ValueError("ODDS_API_KEY must be set.")
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")

    try:
        response = requests.get(
            API_URL,
            params={
                "api_key": api_key,
                "daysFrom": days_from,
                "dateFormat": "iso",
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        raise RuntimeError("The Odds API request failed before receiving a response.") from None
    record_response(response)
    if not response.ok:
        detail = _api_error_detail(response, api_key)
        raise RuntimeError(
            f"The Odds API request failed with HTTP {response.status_code}: {detail}"
        )

    games_data = response.json()
    if not isinstance(games_data, list):
        raise ValueError("The Odds API scores response must be a list.")
    record_metrics(
        records_received=len(games_data), days_from=days_from,
        api_fetched_at=datetime.now(timezone.utc).isoformat(),
    )

    game_records = []
    score_records = []
    for game in games_data:
        if not isinstance(game, dict):
            raise ValueError("Each game in the Odds API scores response must be an object.")

        home_team = game["home_team"]
        away_team = game["away_team"]
        commence_time = game["commence_time"]
        game_id = generate_game_id(home_team, away_team, commence_time)
        game_records.append(
            (game_id, SPORT, home_team, away_team, commence_time)
        )

        team_scores = {
            score.get("name"): score.get("score")
            for score in game.get("scores") or []
            if isinstance(score, dict)
        }
        home_score = team_scores.get(home_team)
        away_score = team_scores.get(away_team)
        if home_score is None or away_score is None:
            continue

        try:
            home_score = int(home_score)
            away_score = int(away_score)
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"The Odds API returned a non-integer score for {home_team} vs {away_team}."
            ) from error

        completed = game.get("completed", False)
        if not isinstance(completed, bool):
            raise ValueError("The Odds API game field 'completed' must be a boolean.")

        score_records.append(
            (
                SPORT,
                home_team,
                away_team,
                commence_time,
                home_score,
                away_score,
                completed,
                game.get("last_update"),
            )
        )

    games_written = scores_written = 0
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
                if game_records:
                    games_written = len(execute_values(
                        cursor,
                        """
                        INSERT INTO game_tracker.games (
                            game_id, sport_key, home_team, away_team, commence_time
                        )
                        SELECT incoming.game_id, incoming.sport_key,
                               incoming.home_team, incoming.away_team,
                               incoming.commence_time::timestamptz
                        FROM (VALUES %s) AS incoming(
                            game_id, sport_key, home_team, away_team, commence_time
                        )
                        WHERE NOT EXISTS (
                            SELECT 1
                            FROM game_tracker.games existing
                            WHERE existing.sport_key = incoming.sport_key
                              AND existing.home_team = incoming.home_team
                              AND existing.away_team = incoming.away_team
                              AND existing.commence_time = incoming.commence_time::timestamptz
                        )
                        ON CONFLICT (game_id) DO NOTHING RETURNING game_id;
                        """,
                        game_records,
                        fetch=True,
                    ))
                if score_records:
                    scores_written = len(execute_values(
                        cursor,
                        """
                        INSERT INTO game_tracker.scores (
                            game_id, home_score, away_score, completed, last_update
                        )
                        SELECT games.game_id, incoming.home_score,
                               incoming.away_score, incoming.completed,
                               incoming.last_update::timestamptz
                        FROM (VALUES %s) AS incoming(
                            sport_key, home_team, away_team, commence_time,
                            home_score, away_score, completed, last_update
                        )
                        JOIN game_tracker.games games
                          ON games.sport_key = incoming.sport_key
                         AND games.home_team = incoming.home_team
                         AND games.away_team = incoming.away_team
                         AND games.commence_time = incoming.commence_time::timestamptz
                        ON CONFLICT (game_id) DO UPDATE SET
                            home_score = EXCLUDED.home_score,
                            away_score = EXCLUDED.away_score,
                            completed = EXCLUDED.completed,
                            last_update = EXCLUDED.last_update
                        WHERE EXCLUDED.last_update IS NULL
                           OR game_tracker.scores.last_update IS NULL
                           OR EXCLUDED.last_update >= game_tracker.scores.last_update
                        RETURNING game_id;
                        """,
                        score_records,
                        fetch=True,
                    ))

    record_metrics(
        games_written=games_written, scores_written=scores_written,
        write_committed_at=datetime.now(timezone.utc).isoformat(),
    )
    logger.info(
        "Processed %d NCAAF games and stored scores for %d games from the last %d days.",
        len(game_records),
        len(score_records),
        days_from,
    )


def _normalize_team_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _parse_cfbd_game_datetime(value: str) -> datetime:
    try:
        game_time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(
            f"CollegeFootballData returned an invalid game start date: {value!r}."
        ) from error
    if game_time.tzinfo is None or game_time.utcoffset() is None:
        raise ValueError(
            f"CollegeFootballData returned a game start date without a timezone: {value!r}."
        )
    return game_time.astimezone(timezone.utc)


def _cfbd_team_aliases(team: dict[str, object]) -> list[str]:
    school = team.get("school")
    if not isinstance(school, str) or not school:
        return []

    aliases = [school, team.get("abbreviation")]
    mascot = team.get("mascot")
    if isinstance(mascot, str) and mascot:
        aliases.append(f"{school} {mascot}")
    alternate_names = team.get("alternateNames") or team.get("alternate_names") or []
    if not isinstance(alternate_names, list):
        raise ValueError(
            "CollegeFootballData team field 'alternateNames' must be a list."
        )
    aliases.extend(name for name in alternate_names if isinstance(name, str))
    if isinstance(mascot, str) and mascot:
        for name in alternate_names:
            if not isinstance(name, str):
                continue
            aliases.append(f"{name} {mascot}")
            if re.search(r"\bst\.?$", name, flags=re.IGNORECASE):
                state_name = re.sub(
                    r"\bst\.?$", "State", name, flags=re.IGNORECASE
                )
                aliases.append(f"{state_name} {mascot}")
    return [alias for alias in aliases if isinstance(alias, str) and alias]


def _cfbd_request(path: str, api_key: str, params: dict[str, int]) -> requests.Response:
    try:
        response = requests.get(
            f"{CFBD_API_URL}{path}",
            headers={"Authorization": f"Bearer {api_key}"},
            params=params,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        raise RuntimeError(
            "The CollegeFootballData API request failed before receiving a response."
        ) from None
    if not response.ok:
        detail = _api_error_detail(response, api_key)
        raise RuntimeError(
            "The CollegeFootballData API request failed with "
            f"HTTP {response.status_code}: {detail}"
        )
    return response


def _build_cfbd_team_aliases(teams_data: list[object]) -> dict[str, set[str]]:
    aliases: dict[str, set[str]] = {}
    for team in teams_data:
        if not isinstance(team, dict):
            raise ValueError(
                "Each team in the CollegeFootballData response must be an object."
            )
        school = team.get("school")
        if not isinstance(school, str) or not school:
            continue
        for alias in _cfbd_team_aliases(team):
            aliases.setdefault(_normalize_team_name(alias), set()).add(school)
    return aliases


def backfill_existing_scores_from_cfbd() -> None:
    """Backfill missing scores for existing NCAAF games using CFBD history."""
    api_key = os.getenv("CFBD_API_KEY")
    database_url = os.getenv("DATABASE_URL")
    if not api_key:
        raise ValueError("CFBD_API_KEY must be set.")
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")

    with closing(psycopg2.connect(database_url)) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT games.game_id, games.home_team, games.away_team,
                       games.commence_time
                FROM game_tracker.games AS games
                LEFT JOIN game_tracker.scores AS scores USING (game_id)
                WHERE games.sport_key = %s
                  AND scores.game_id IS NULL
                ORDER BY games.commence_time;
                """,
                (SPORT,),
            )
            pending_games = cursor.fetchall()

    if not pending_games:
        logger.info("No NCAAF games are missing score rows.")
        return

    teams_response = _cfbd_request("/teams", api_key, {})
    teams_data = teams_response.json()
    if not isinstance(teams_data, list):
        raise ValueError("The CollegeFootballData teams response must be a list.")
    team_aliases = _build_cfbd_team_aliases(teams_data)

    years = sorted({game[3].year for game in pending_games})
    cfbd_games_by_key: dict[
        tuple[str, str], list[tuple[datetime, dict[str, object]]]
    ] = {}
    for year in years:
        games_response = _cfbd_request("/games", api_key, {"year": year})
        games_data = games_response.json()
        if not isinstance(games_data, list):
            raise ValueError(
                f"The CollegeFootballData games response for {year} must be a list."
            )
        for game in games_data:
            if not isinstance(game, dict):
                raise ValueError(
                    "Each game in the CollegeFootballData response must be an object."
                )
            home_team = game.get("homeTeam") or game.get("home_team")
            away_team = game.get("awayTeam") or game.get("away_team")
            start_date = game.get("startDate") or game.get("start_date")
            if not all(isinstance(value, str) and value for value in (
                home_team,
                away_team,
                start_date,
            )):
                continue
            start_time = _parse_cfbd_game_datetime(start_date)
            cfbd_games_by_key.setdefault(
                (_normalize_team_name(home_team), _normalize_team_name(away_team)),
                [],
            ).append((start_time, game))

    update_timestamp = datetime.now(timezone.utc)
    score_records = []
    unmatched_games = []
    for game_id, home_team, away_team, commence_time in pending_games:
        home_alias = team_aliases.get(_normalize_team_name(home_team), set())
        away_alias = team_aliases.get(_normalize_team_name(away_team), set())
        if len(home_alias) != 1 or len(away_alias) != 1:
            unmatched_games.append((game_id, home_team, away_team, "team alias"))
            continue

        game_datetime = commence_time.astimezone(timezone.utc)
        candidates = cfbd_games_by_key.get(
            (
                _normalize_team_name(next(iter(home_alias))),
                _normalize_team_name(next(iter(away_alias))),
            ),
            [],
        )
        matches = [
            cfbd_game
            for start_time, cfbd_game in candidates
            if abs(start_time - game_datetime) <= timedelta(hours=18)
        ]
        if len(matches) != 1:
            unmatched_games.append(
                (game_id, home_team, away_team, "no unique game/date match")
            )
            continue

        cfbd_game = matches[0]
        home_score = cfbd_game.get("homePoints")
        if home_score is None:
            home_score = cfbd_game.get("home_points")
        away_score = cfbd_game.get("awayPoints")
        if away_score is None:
            away_score = cfbd_game.get("away_points")
        if home_score is None or away_score is None:
            unmatched_games.append((game_id, home_team, away_team, "score unavailable"))
            continue
        completed = cfbd_game.get("completed")
        if not isinstance(completed, bool):
            raise ValueError(
                "CollegeFootballData game field 'completed' must be a boolean."
            )
        if not completed:
            unmatched_games.append((game_id, home_team, away_team, "game not completed"))
            continue

        score_records.append(
            (
                game_id,
                int(home_score),
                int(away_score),
                completed,
                update_timestamp,
            )
        )

    with closing(psycopg2.connect(database_url)) as connection:
        with connection:
            with connection.cursor() as cursor:
                if score_records:
                    execute_values(
                        cursor,
                        """
                        INSERT INTO game_tracker.scores (
                            game_id, home_score, away_score, completed, last_update
                        )
                        VALUES %s
                        ON CONFLICT (game_id) DO NOTHING;
                        """,
                        score_records,
                    )

    logger.info(
        "Backfilled scores for %d of %d NCAAF games missing scores.",
        len(score_records),
        len(pending_games),
    )
    if unmatched_games:
        logger.warning(
            "%d games were not matched to a unique completed CFBD result: %s",
            len(unmatched_games),
            "; ".join(
                f"{home} vs {away} ({reason})"
                for _, home, away, reason in unmatched_games
            ),
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch recent NCAAF scores or backfill existing games from history."
    )
    parser.add_argument(
        "--source",
        choices=("odds-api", "cfbd"),
        default="odds-api",
        help="Use Odds API for recent scores or CFBD for historical game results.",
    )
    parser.add_argument(
        "--days-from",
        type=int,
        default=None,
        choices=range(1, MAX_DAYS_FROM + 1),
        help="Include completed Odds API games from this many past days (default: 3).",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.source == "cfbd":
        if args.days_from is not None:
            parser.error("--days-from can only be used with --source odds-api.")
        backfill_existing_scores_from_cfbd()
    else:
        fetch_and_store_scores(args.days_from or DEFAULT_DAYS_FROM)
