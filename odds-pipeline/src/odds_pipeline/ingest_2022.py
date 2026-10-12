import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule

GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in """
        2022-08-27 2022-08-28 2022-09-01 2022-09-02 2022-09-03
        2022-09-04 2022-09-06 2022-09-09 2022-09-10 2022-09-11
        2022-09-16 2022-09-17 2022-09-18 2022-09-22 2022-09-23
        2022-09-24 2022-09-25 2022-09-30 2022-10-01 2022-10-02
        2022-10-05 2022-10-07 2022-10-08 2022-10-09 2022-10-12
        2022-10-13 2022-10-14 2022-10-15 2022-10-16 2022-10-19
        2022-10-20 2022-10-21 2022-10-22 2022-10-23 2022-10-27
        2022-10-28 2022-10-29 2022-10-30 2022-11-01 2022-11-02
        2022-11-03 2022-11-04 2022-11-05 2022-11-06 2022-11-09
        2022-11-10 2022-11-11 2022-11-12 2022-11-13 2022-11-16
        2022-11-17 2022-11-18 2022-11-19 2022-11-20 2022-11-23
        2022-11-25 2022-11-26 2022-11-27 2022-12-02 2022-12-03
        2022-12-04 2022-12-10 2022-12-16 2022-12-17 2022-12-18
        2022-12-19 2022-12-20 2022-12-21 2022-12-22 2022-12-23
        2022-12-25 2022-12-26 2022-12-27 2022-12-28 2022-12-29
        2022-12-30 2022-12-31 2023-01-01 2023-01-02 2023-01-10
    """.split()
)


def ingest_2022(*, dry_run: bool = False, force: bool = False) -> None:
    """Ingest one historical odds snapshot per 2022 FBS game date."""
    ingest_schedule("2022", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "2022 FBS game date, including postseason games."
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
    ingest_2022(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
