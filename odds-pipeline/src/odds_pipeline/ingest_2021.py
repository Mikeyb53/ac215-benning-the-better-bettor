import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule

GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in """
        2021-08-28 2021-08-29 2021-09-02 2021-09-03 2021-09-04
        2021-09-05 2021-09-07 2021-09-10 2021-09-11 2021-09-12
        2021-09-17 2021-09-18 2021-09-19 2021-09-23 2021-09-24
        2021-09-25 2021-09-26 2021-09-30 2021-10-01 2021-10-02
        2021-10-03 2021-10-07 2021-10-08 2021-10-09 2021-10-10
        2021-10-12 2021-10-14 2021-10-15 2021-10-16 2021-10-17
        2021-10-20 2021-10-21 2021-10-22 2021-10-23 2021-10-24
        2021-10-28 2021-10-29 2021-10-30 2021-10-31 2021-11-02
        2021-11-03 2021-11-04 2021-11-05 2021-11-06 2021-11-07
        2021-11-10 2021-11-11 2021-11-12 2021-11-13 2021-11-14
        2021-11-17 2021-11-18 2021-11-19 2021-11-20 2021-11-21
        2021-11-24 2021-11-25 2021-11-26 2021-11-27 2021-11-28
        2021-12-04 2021-12-05 2021-12-11 2021-12-17 2021-12-18
        2021-12-19 2021-12-20 2021-12-21 2021-12-22 2021-12-23
        2021-12-24 2021-12-25 2021-12-27 2021-12-28 2021-12-29
        2021-12-30 2021-12-31 2022-01-01 2022-01-02 2022-01-05
        2022-01-11
    """.split()
)


def ingest_2021(*, dry_run: bool = False, force: bool = False) -> None:
    """Ingest one historical odds snapshot per 2021 FBS game date."""
    ingest_schedule("2021", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "2021 FBS game date, including postseason games."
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
    ingest_2021(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
