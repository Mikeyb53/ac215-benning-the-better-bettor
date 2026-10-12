import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule

GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in """
        2023-08-26 2023-08-27 2023-08-31 2023-09-01 2023-09-02
        2023-09-03 2023-09-05 2023-09-08 2023-09-09 2023-09-10
        2023-09-14 2023-09-15 2023-09-16 2023-09-17 2023-09-21
        2023-09-22 2023-09-23 2023-09-24 2023-09-28 2023-09-29
        2023-09-30 2023-10-01 2023-10-05 2023-10-06 2023-10-07
        2023-10-08 2023-10-10 2023-10-11 2023-10-12 2023-10-13
        2023-10-14 2023-10-15 2023-10-17 2023-10-18 2023-10-19
        2023-10-20 2023-10-21 2023-10-22 2023-10-24 2023-10-25
        2023-10-26 2023-10-27 2023-10-28 2023-10-29 2023-10-31
        2023-11-01 2023-11-02 2023-11-03 2023-11-04 2023-11-05
        2023-11-08 2023-11-09 2023-11-10 2023-11-11 2023-11-12
        2023-11-15 2023-11-16 2023-11-17 2023-11-18 2023-11-19
        2023-11-22 2023-11-24 2023-11-25 2023-11-26 2023-12-02
        2023-12-03 2023-12-09 2023-12-16 2023-12-17 2023-12-18
        2023-12-20 2023-12-22 2023-12-23 2023-12-24 2023-12-26
        2023-12-27 2023-12-28 2023-12-29 2023-12-30 2024-01-01
        2024-01-02 2024-01-09
    """.split()
)


def ingest_2023(*, dry_run: bool = False, force: bool = False) -> None:
    """Ingest one historical odds snapshot per 2023 FBS game date."""
    ingest_schedule("2023", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "2023 FBS game date, including postseason games."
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
    ingest_2023(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
