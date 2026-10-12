import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule

GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in """
        2025-08-23 2025-08-28 2025-08-29 2025-08-30 2025-08-31
        2025-09-02 2025-09-05 2025-09-06 2025-09-07 2025-09-11
        2025-09-12 2025-09-13 2025-09-14 2025-09-18 2025-09-19
        2025-09-20 2025-09-21 2025-09-25 2025-09-26 2025-09-27
        2025-09-28 2025-10-03 2025-10-04 2025-10-05 2025-10-08
        2025-10-09 2025-10-10 2025-10-11 2025-10-12 2025-10-14
        2025-10-15 2025-10-16 2025-10-17 2025-10-18 2025-10-19
        2025-10-21 2025-10-22 2025-10-23 2025-10-24 2025-10-25
        2025-10-26 2025-10-29 2025-10-30 2025-10-31 2025-11-01
        2025-11-02 2025-11-05 2025-11-06 2025-11-07 2025-11-08
        2025-11-09 2025-11-12 2025-11-13 2025-11-14 2025-11-15
        2025-11-16 2025-11-19 2025-11-20 2025-11-21 2025-11-22
        2025-11-23 2025-11-25 2025-11-26 2025-11-28 2025-11-29
        2025-11-30 2025-12-06 2025-12-07 2025-12-13 2025-12-14
        2025-12-17 2025-12-18 2025-12-19 2025-12-20 2025-12-21
        2025-12-22 2025-12-23 2025-12-24 2025-12-25 2025-12-26
        2025-12-27 2025-12-28 2025-12-29 2025-12-30 2025-12-31
        2026-01-01 2026-01-02 2026-01-03 2026-01-09 2026-01-10
        2026-01-20
    """.split()
)


def ingest_2025(*, dry_run: bool = False, force: bool = False) -> None:
    """Ingest one historical odds snapshot per 2025 FBS game date."""
    ingest_schedule("2025", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "2025 FBS game date, including postseason games."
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
    ingest_2025(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
