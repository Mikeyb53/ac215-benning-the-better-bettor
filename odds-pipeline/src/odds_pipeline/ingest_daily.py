import argparse
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Sequence

from .historical_schedule_ingestion import (
    HISTORICAL_ODDS_CREDITS_PER_REQUEST,
    snapshot_timestamp,
)
from .odds_ingestion import fetch_and_store_historical_odds
from .observability import observe_run


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one NCAAF historical odds snapshot at 12:00 UTC, including "
            "all returned upcoming games regardless of their scheduled date."
        )
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        help=(
            "Snapshot date (YYYY-MM-DD); defaults to the latest elapsed "
            "12:00 UTC, using yesterday before noon UTC."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview the snapshot and maximum credits without API or database access.",
    )
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    target_date = args.date
    if target_date is None:
        target_date = now.date()
        if now.hour < 12:
            target_date -= timedelta(days=1)
    timestamp = snapshot_timestamp(target_date)
    if datetime.fromisoformat(timestamp.replace("Z", "+00:00")) > now:
        parser.error("The requested snapshot's 12:00 UTC time has not arrived yet.")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    if args.dry_run:
        print(
            f"Snapshot: {timestamp}; all returned game dates included. "
            f"Maximum cost: {HISTORICAL_ODDS_CREDITS_PER_REQUEST} credits."
        )
        return
    scheduled_for = now.replace(hour=12, minute=15, second=0, microsecond=0)
    if now < scheduled_for:
        scheduled_for -= timedelta(days=1)
    with observe_run("odds", scheduled_for, timestamp):
        fetch_and_store_historical_odds(timestamp)


if __name__ == "__main__":
    main()
