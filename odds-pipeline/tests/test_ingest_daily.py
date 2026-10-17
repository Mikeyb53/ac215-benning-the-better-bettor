import contextlib
import io
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from odds_pipeline import ingest_daily


class DailyIngestionTests(unittest.TestCase):
    def run_at(self, now, argv):
        with (
            patch("odds_pipeline.ingest_daily.datetime") as clock,
            patch(
                "odds_pipeline.ingest_daily.fetch_and_store_historical_odds"
            ) as fetch,
            patch("odds_pipeline.ingest_daily.observe_run") as observe,
        ):
            clock.now.return_value = now
            clock.fromisoformat.side_effect = datetime.fromisoformat
            ingest_daily.main(argv)
            if "--dry-run" in argv:
                observe.assert_not_called()
            else:
                self.assertEqual(observe.call_args.args[0], "odds")
        return fetch

    def test_after_noon_requests_today_even_without_game_schedule(self):
        fetch = self.run_at(
            datetime(2026, 10, 15, 12, 15, tzinfo=timezone.utc), []
        )
        fetch.assert_called_once_with("2026-10-15T12:00:00Z")

    def test_before_noon_uses_previous_day_across_year_boundary(self):
        fetch = self.run_at(
            datetime(2027, 1, 1, 0, 15, tzinfo=timezone.utc), []
        )
        fetch.assert_called_once_with("2026-12-31T12:00:00Z")

    def test_at_noon_uses_today(self):
        fetch = self.run_at(
            datetime(2026, 10, 15, 12, tzinfo=timezone.utc), []
        )
        fetch.assert_called_once_with("2026-10-15T12:00:00Z")

    def test_explicit_date_supports_replay(self):
        fetch = self.run_at(
            datetime(2026, 10, 15, 12, 15, tzinfo=timezone.utc),
            ["--date", "2026-10-13"],
        )
        fetch.assert_called_once_with("2026-10-13T12:00:00Z")

    def test_dry_run_needs_no_api_or_database(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            fetch = self.run_at(
                datetime(2026, 10, 15, 12, 15, tzinfo=timezone.utc), ["--dry-run"]
            )
        fetch.assert_not_called()
        self.assertIn("2026-10-15T12:00:00Z", output.getvalue())
        self.assertIn("20 credits", output.getvalue())

    def test_invalid_or_future_dates_fail_without_ingestion(self):
        for value in ("not-a-date", "2026-02-30", "2026-10-16", "2026-10-15"):
            with (
                self.subTest(value=value),
                contextlib.redirect_stderr(io.StringIO()),
                patch("odds_pipeline.ingest_daily.datetime") as clock,
                patch(
                    "odds_pipeline.ingest_daily.fetch_and_store_historical_odds"
                ) as fetch,
            ):
                clock.now.return_value = datetime(
                    2026, 10, 15, 10, tzinfo=timezone.utc
                )
                clock.fromisoformat.side_effect = datetime.fromisoformat
                with self.assertRaises(SystemExit) as raised:
                    ingest_daily.main(["--date", value])
                self.assertEqual(raised.exception.code, 2)
                fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
