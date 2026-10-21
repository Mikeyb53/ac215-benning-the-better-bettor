import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from odds_pipeline import poll_scores


class ScorePollingTests(unittest.TestCase):
    @patch("odds_pipeline.poll_scores.fetch_and_store_scores")
    @patch("odds_pipeline.poll_scores.psycopg2.connect")
    def test_hourly_poll_does_not_require_active_game(self, connect, fetch):
        poll_scores.poll_scores(datetime(2026, 10, 16, 10, tzinfo=timezone.utc))
        connect.assert_not_called()
        fetch.assert_called_once_with()

    @patch.dict(os.environ, {"DATABASE_URL": "postgresql://test"}, clear=True)
    @patch("odds_pipeline.poll_scores.fetch_and_store_scores")
    @patch("odds_pipeline.poll_scores.psycopg2.connect")
    def test_quarter_hour_gate_uses_bounded_unfinished_game_query(self, connect, fetch):
        cursor = connect.return_value.cursor.return_value.__enter__.return_value
        for minute in (15, 30, 45):
            for active in (False, True):
                with self.subTest(minute=minute, active=active):
                    fetch.reset_mock()
                    cursor.fetchone.return_value = (active,)
                    now = datetime(2026, 10, 16, 10, minute, tzinfo=timezone.utc)
                    poll_scores.poll_scores(now)
                    sql, params = cursor.execute.call_args.args
                    self.assertIn("LEFT JOIN game_tracker.scores", sql)
                    self.assertIn("games.commence_time >= %s", sql)
                    self.assertIn("games.commence_time <= %s", sql)
                    self.assertIn("scores.completed IS NOT TRUE", sql)
                    self.assertEqual(
                        params,
                        (poll_scores.SPORT, now - timedelta(hours=6), now),
                    )
                    self.assertEqual(fetch.call_count, int(active))
        self.assertEqual(connect.return_value.close.call_count, 6)

    @patch("odds_pipeline.poll_scores.fetch_and_store_scores")
    def test_normalizes_timezone_before_deciding_hourly_poll(self, fetch):
        poll_scores.poll_scores(
            datetime(2026, 10, 16, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        )
        fetch.assert_called_once_with()

    @patch("odds_pipeline.poll_scores.fetch_and_store_scores")
    def test_invalid_trigger_fails_before_polling(self, fetch):
        for now in (
            datetime(2026, 10, 16, 10),
            datetime(2026, 10, 16, 10, 7, tzinfo=timezone.utc),
        ):
            with self.subTest(now=now), self.assertRaises(ValueError):
                poll_scores.poll_scores(now)
        fetch.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch("odds_pipeline.poll_scores.fetch_and_store_scores")
    def test_missing_database_configuration_is_an_error(self, fetch):
        with self.assertRaisesRegex(ValueError, "DATABASE_URL"):
            poll_scores.poll_scores(datetime(2026, 10, 16, 10, 15, tzinfo=timezone.utc))
        fetch.assert_not_called()

    @patch.dict(os.environ, {"DATABASE_URL": "postgresql://test"}, clear=True)
    @patch("odds_pipeline.poll_scores.fetch_and_store_scores")
    @patch(
        "odds_pipeline.poll_scores.psycopg2.connect",
        side_effect=poll_scores.psycopg2.OperationalError("connection failed"),
    )
    def test_database_failure_propagates(self, connect, fetch):
        with self.assertRaises(poll_scores.psycopg2.OperationalError):
            poll_scores.poll_scores(datetime(2026, 10, 16, 10, 15, tzinfo=timezone.utc))
        fetch.assert_not_called()

    @patch(
        "odds_pipeline.poll_scores.fetch_and_store_scores",
        side_effect=RuntimeError("API failed"),
    )
    def test_ingestion_failure_propagates(self, fetch):
        with self.assertRaisesRegex(RuntimeError, "API failed"):
            poll_scores.poll_scores(datetime(2026, 10, 16, 10, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
