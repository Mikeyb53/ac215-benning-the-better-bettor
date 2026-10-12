import logging
import os
from contextlib import closing
from datetime import date, datetime, time, timezone
from typing import Sequence

import psycopg2

from .odds_ingestion import (
    SPORT,
    fetch_and_store_historical_odds,
)

SNAPSHOT_TIME_UTC = time(12, 0)
HISTORICAL_ODDS_CREDITS_PER_REQUEST = 20
logger = logging.getLogger(__name__)


def snapshot_timestamp(game_date: date) -> str:
    snapshot = datetime.combine(game_date, SNAPSHOT_TIME_UTC, tzinfo=timezone.utc)
    return snapshot.isoformat().replace("+00:00", "Z")


def existing_snapshot_dates(game_dates: Sequence[date]) -> set[date]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL must be set.")
    if not game_dates:
        return set()

    with closing(psycopg2.connect(database_url)) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT DISTINCT (games.commence_time AT TIME ZONE 'UTC')::date
                FROM game_tracker.market_snapshots AS snapshots
                JOIN game_tracker.games AS games USING (game_id)
                WHERE games.sport_key = %s
                  AND (games.commence_time AT TIME ZONE 'UTC')::date = ANY(%s)
                  AND (snapshots.snapshot_timestamp AT TIME ZONE 'UTC')::date
                      = (games.commence_time AT TIME ZONE 'UTC')::date;
                """,
                (SPORT, list(game_dates)),
            )
            return {row[0] for row in cursor.fetchall()}


def ingest_schedule(
    season_label: str,
    game_dates: Sequence[date],
    *,
    dry_run: bool = False,
    force: bool = False,
) -> None:
    """Fetch one historical odds snapshot per scheduled game date."""
    if not game_dates:
        raise ValueError("game_dates must contain at least one date.")
    if tuple(sorted(set(game_dates))) != tuple(game_dates):
        raise ValueError("game_dates must be unique and sorted.")

    now_utc = datetime.now(timezone.utc)
    eligible_dates = [
        game_date
        for game_date in game_dates
        if datetime.combine(game_date, SNAPSHOT_TIME_UTC, tzinfo=timezone.utc)
        <= now_utc
    ]
    future_dates = len(game_dates) - len(eligible_dates)

    if dry_run:
        for game_date in game_dates:
            print(snapshot_timestamp(game_date))
        print(
            f"{len(game_dates)} dates listed; {len(eligible_dates)} currently "
            f"eligible and {future_dates} future dates deferred. "
            f"Maximum cost if every response contains odds: "
            f"{len(game_dates) * HISTORICAL_ODDS_CREDITS_PER_REQUEST} credits."
        )
        return

    existing_dates = set() if force else existing_snapshot_dates(eligible_dates)
    requested_count = 0
    skipped_count = 0
    deferred_count = 0
    for game_date in game_dates:
        if (
            datetime.combine(game_date, SNAPSHOT_TIME_UTC, tzinfo=timezone.utc)
            > now_utc
        ):
            logger.info(
                "Deferring %s; its 12:00 UTC snapshot time has not arrived yet.",
                game_date,
            )
            deferred_count += 1
            continue
        if game_date in existing_dates:
            logger.info(
                "Skipping %s; a snapshot for games on that UTC date is already stored.",
                game_date,
            )
            skipped_count += 1
            continue

        fetch_and_store_historical_odds(snapshot_timestamp(game_date))
        requested_count += 1

    logger.info(
        "%s schedule run finished: %d dates requested, %d dates skipped as "
        "already stored, %d future dates deferred.",
        season_label,
        requested_count,
        skipped_count,
        deferred_count,
    )
