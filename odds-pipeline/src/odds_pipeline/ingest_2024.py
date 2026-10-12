import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule

GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in """
        2024-08-24 2024-08-25 2024-08-30 2024-08-31 2024-09-01
        2024-09-02 2024-09-06 2024-09-07 2024-09-08 2024-09-12
        2024-09-13 2024-09-14 2024-09-15 2024-09-19 2024-09-20
        2024-09-21 2024-09-22 2024-09-26 2024-09-27 2024-09-28
        2024-09-29 2024-10-03 2024-10-04 2024-10-05 2024-10-06
        2024-10-08 2024-10-09 2024-10-10 2024-10-11 2024-10-12
        2024-10-13 2024-10-15 2024-10-16 2024-10-17 2024-10-18
        2024-10-19 2024-10-20 2024-10-22 2024-10-23 2024-10-24
        2024-10-25 2024-10-26 2024-10-27 2024-10-29 2024-10-30
        2024-10-31 2024-11-01 2024-11-02 2024-11-03 2024-11-06
        2024-11-07 2024-11-08 2024-11-09 2024-11-10 2024-11-13
        2024-11-14 2024-11-15 2024-11-16 2024-11-17 2024-11-20
        2024-11-21 2024-11-22 2024-11-23 2024-11-24 2024-11-27
        2024-11-29 2024-11-30 2024-12-01 2024-12-07 2024-12-08
        2024-12-14 2024-12-15 2024-12-18 2024-12-19 2024-12-20
        2024-12-21 2024-12-22 2024-12-23 2024-12-25 2024-12-26
        2024-12-27 2024-12-28 2024-12-29 2024-12-30 2024-12-31
        2025-01-01 2025-01-02 2025-01-03 2025-01-04 2025-01-10
        2025-01-11 2025-01-21
    """.split()
)


def ingest_2024(*, dry_run: bool = False, force: bool = False) -> None:
    """Ingest one historical odds snapshot per 2024 FBS game date."""
    ingest_schedule("2024", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "2024 FBS game date, including postseason games."
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List snapshot timestamps and estimated maximum credits without calling APIs.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Request dates even when a same-day snapshot is already stored.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    ingest_2024(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
