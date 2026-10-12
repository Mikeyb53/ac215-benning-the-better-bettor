import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule

# This is the currently published regular-season schedule; CFBD has not listed
# 2026 postseason games yet, so refresh these dates when those games are posted.
#         2026-10-13 2026-10-14 2026-10-15 2026-10-16
#         2026-10-17 2026-10-18 2026-10-20 2026-10-22 2026-10-23
#         2026-10-24 2026-10-25 2026-10-27 2026-10-28 2026-10-29
#         2026-10-30 2026-10-31 2026-11-01 2026-11-04 2026-11-06
#         2026-11-07 2026-11-08 2026-11-11 2026-11-13 2026-11-14
#         2026-11-15 2026-11-18 2026-11-20 2026-11-21 2026-11-22
#         2026-11-24 2026-11-25 2026-11-27 2026-11-28 2026-11-29
#         2026-12-12
GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in """
        2026-08-29 2026-08-30 2026-09-03 2026-09-04 2026-09-05
        2026-09-06 2026-09-07 2026-09-11 2026-09-12 2026-09-13
        2026-09-17 2026-09-18 2026-09-19 2026-09-20 2026-09-24
        2026-09-25 2026-09-26 2026-09-27 2026-10-02 2026-10-03
        2026-10-04 2026-10-07 2026-10-08 2026-10-09 2026-10-10
        2026-10-11 
    """.split()

)


def ingest_2026(*, dry_run: bool = False, force: bool = False) -> None:
    """Ingest one historical odds snapshot per currently published 2026 date."""
    ingest_schedule("2026", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "currently published 2026 FBS game date."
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
    ingest_2026(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
