import logging
import os
from contextlib import closing
from datetime import datetime, timedelta, timezone

import psycopg2

from .odds_ingestion import SPORT
from .score_ingestion import fetch_and_store_scores
from .observability import observe_run, record_metrics, record_skip

logger = logging.getLogger(__name__)


def poll_scores(now: datetime) -> None:
    """Run on UTC quarter-hours, polling hourly unless a game may be live."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Score polling requires a timezone-aware timestamp.")
    now = now.astimezone(timezone.utc)
    if now.minute % 15:
        raise ValueError("Score polling must be triggered on a UTC quarter-hour.")

    if now.minute != 0:
        database_url = os.getenv("DATABASE_URL")
        if not database_url:
            raise ValueError("DATABASE_URL must be set.")
        with closing(psycopg2.connect(database_url)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM game_tracker.games AS games
                        LEFT JOIN game_tracker.scores AS scores USING (game_id)
                        WHERE games.sport_key = %s
                          AND games.commence_time >= %s
                          AND games.commence_time <= %s
                          AND scores.completed IS NOT TRUE
                    );
                    """,
                    (SPORT, now - timedelta(hours=6), now),
                )
                active_games = cursor.fetchone()[0]
        if not active_games:
            record_metrics(polling_mode="idle")
            record_skip("no_active_games")
            logger.info("Skipping score API poll: no unfinished games in the last six hours.")
            return

    record_metrics(polling_mode="hourly" if now.minute == 0 else "active")
    logger.info("Polling recent scores at %s.", now.isoformat())
    fetch_and_store_scores()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    now = datetime.now(timezone.utc)
    slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
    with observe_run("scores", slot):
        poll_scores(now)


if __name__ == "__main__":
    main()
