import argparse
import logging
from datetime import date
from typing import Sequence

from .historical_schedule_ingestion import ingest_schedule
GAME_DATES = tuple(
    date.fromisoformat(value)
    for value in (
        "2020-08-30",
        "2020-09-04",
        "2020-09-05",
        "2020-09-06",
        "2020-09-08",
        "2020-09-11",
        "2020-09-12",
        "2020-09-13",
        "2020-09-18",
        "2020-09-19",
        "2020-09-20",
        "2020-09-24",
        "2020-09-26",
        "2020-09-27",
        "2020-10-02",
        "2020-10-03",
        "2020-10-04",
        "2020-10-08",
        "2020-10-09",
        "2020-10-10",
        "2020-10-11",
        "2020-10-14",
        "2020-10-15",
        "2020-10-16",
        "2020-10-17",
        "2020-10-18",
        "2020-10-22",
        "2020-10-23",
        "2020-10-24",
        "2020-10-25",
        "2020-10-29",
        "2020-10-30",
        "2020-10-31",
        "2020-11-01",
        "2020-11-04",
        "2020-11-05",
        "2020-11-06",
        "2020-11-07",
        "2020-11-08",
        "2020-11-11",
        "2020-11-12",
        "2020-11-13",
        "2020-11-14",
        "2020-11-15",
        "2020-11-18",
        "2020-11-19",
        "2020-11-20",
        "2020-11-21",
        "2020-11-22",
        "2020-11-27",
        "2020-11-28",
        "2020-11-29",
        "2020-12-03",
        "2020-12-04",
        "2020-12-05",
        "2020-12-06",
        "2020-12-07",
        "2020-12-10",
        "2020-12-11",
        "2020-12-12",
        "2020-12-13",
        "2020-12-19",
        "2020-12-20",
        "2020-12-21",
        "2020-12-22",
        "2020-12-23",
        "2020-12-24",
        "2020-12-25",
        "2020-12-26",
        "2020-12-27",
        "2020-12-29",
        "2020-12-30",
        "2020-12-31",
        "2021-01-01",
        "2021-01-02",
        "2021-01-03",
        "2021-01-12",
    )
)
def ingest_2020(
    *,
    dry_run: bool = False,
    force: bool = False,
) -> None:
    """Ingest one historical odds snapshot for each 2020 FBS game date."""
    ingest_schedule("2020", GAME_DATES, dry_run=dry_run, force=force)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ingest one historical NCAAF odds snapshot at 12:00 UTC for each "
            "2020 FBS game date, including postseason games."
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
        help="Request every date even when a same-day snapshot is already stored.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    ingest_2020(dry_run=args.dry_run, force=args.force)


if __name__ == "__main__":
    main()
