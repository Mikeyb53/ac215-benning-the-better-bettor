"""Opt-in integration test against a disposable, pre-migrated PostgreSQL DB."""

import os
import unittest
import uuid
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import psycopg2

from odds_pipeline import observability, odds_ingestion, score_ingestion


@unittest.skipUnless(os.getenv("PIPELINE_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class PipelinePostgresTests(unittest.TestCase):
    def test_committed_counts_across_pages_duplicates_and_stale_scores(self):
        url = os.environ["PIPELINE_TEST_DATABASE_URL"]
        prefix = uuid.uuid4().hex[:8]
        timestamp = "2026-10-15T12:00:00Z"
        games = [
            {
                "home_team": f"Home {prefix} {i}", "away_team": f"Away {prefix} {i}",
                "commence_time": "2026-10-15T17:00:00Z",
                "bookmakers": [{"key": f"test_{prefix}", "title": "Fixture", "markets": []}],
                "completed": True, "last_update": "2026-10-15T22:00:00Z",
                "scores": [
                    {"name": f"Home {prefix} {i}", "score": "21"},
                    {"name": f"Away {prefix} {i}", "score": "14"},
                ],
            }
            for i in range(205)
        ]
        response = Mock(ok=True, status_code=200, headers={"x-requests-remaining": "900"})
        runs = []
        try:
            with (
                patch.dict(os.environ, {"DATABASE_URL": url, "ODDS_API_KEY": "fixture"}, clear=True),
                patch("odds_pipeline.odds_ingestion.requests.get", return_value=response),
            ):
                response.json.return_value = {"timestamp": timestamp, "data": games}
                for expected in (205, 0):
                    with observability.observe_run("odds", datetime.now(timezone.utc), timestamp) as run:
                        runs.append(run.run_id)
                        odds_ingestion.fetch_and_store_historical_odds(timestamp)
                    self.assertEqual(run.metrics["games_written"], expected)
                    self.assertEqual(run.metrics["snapshots_written"], expected)
                response.json.return_value = games
                for expected in (205, 0):
                    with observability.observe_run("scores", datetime.now(timezone.utc)) as run:
                        runs.append(run.run_id)
                        score_ingestion.fetch_and_store_scores()
                    self.assertEqual(run.metrics["games_written"], 0)
                    self.assertEqual(run.metrics["scores_written"], expected)
                    for game in games:
                        game["last_update"] = "2026-10-15T21:00:00Z"
                with closing(psycopg2.connect(url)) as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT status, metrics FROM pipeline_ops.runs WHERE run_id = %s",
                            (run.run_id,),
                        )
                        status, metrics = cursor.fetchone()
                        self.assertEqual(status, "succeeded")
                        self.assertEqual(metrics["scores_written"], 0)
                        self.assertEqual(metrics["records_received"], 205)
                broken_game = {
                    "home_team": f"Home {prefix} rollback", "away_team": "Rollback away",
                    "commence_time": "2026-10-15T17:00:00Z",
                    "bookmakers": [{
                        "key": f"test_{prefix}", "title": "Fixture",
                        "markets": [{
                            "key": "h2h", "outcomes": [
                                {"name": f"Home {prefix} rollback", "price": "not-an-integer"}
                            ],
                        }],
                    }],
                }
                response.json.return_value = {"timestamp": timestamp, "data": [broken_game]}
                with self.assertRaises(psycopg2.Error):
                    with observability.observe_run("odds", datetime.now(timezone.utc), timestamp) as run:
                        runs.append(run.run_id)
                        odds_ingestion.fetch_and_store_historical_odds(timestamp)
                self.assertEqual(run.status, "failed")
                self.assertNotIn("snapshots_written", run.metrics)
                self.assertNotIn("games_written", run.metrics)
                with closing(psycopg2.connect(url)) as connection:
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT count(*) FROM game_tracker.games WHERE home_team = %s",
                            (broken_game["home_team"],),
                        )
                        self.assertEqual(cursor.fetchone()[0], 0)
        finally:
            with closing(psycopg2.connect(url)) as connection:
                with connection:
                    with connection.cursor() as cursor:
                        cursor.execute("DELETE FROM pipeline_ops.runs WHERE run_id = ANY(%s::uuid[])", (runs,))
                        for table in ("market_snapshots", "scores"):
                            cursor.execute(
                                f"DELETE FROM game_tracker.{table} WHERE game_id IN "
                                "(SELECT game_id FROM game_tracker.games WHERE home_team LIKE %s)",
                                (f"Home {prefix} %",),
                            )
                        cursor.execute("DELETE FROM game_tracker.games WHERE home_team LIKE %s", (f"Home {prefix} %",))
                        cursor.execute("DELETE FROM game_tracker.bookmakers WHERE bookmaker_key = %s", (f"test_{prefix}",))


if __name__ == "__main__":
    unittest.main()
