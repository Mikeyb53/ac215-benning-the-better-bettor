import contextlib
import io
import unittest
from datetime import date
from unittest.mock import call, patch

from odds_pipeline import ingest_2020


class Ingest2020Tests(unittest.TestCase):
    def test_schedule_includes_2020_fbs_dates_through_cfp_championship(self):
        self.assertEqual(len(ingest_2020.GAME_DATES), 77)
        self.assertEqual(ingest_2020.GAME_DATES[0], date(2020, 8, 30))
        self.assertEqual(ingest_2020.GAME_DATES[-1], date(2021, 1, 12))
        self.assertIn(date(2020, 12, 21), ingest_2020.GAME_DATES)
        self.assertIn(date(2021, 1, 12), ingest_2020.GAME_DATES)
        self.assertFalse(
            any(
                game_date.year == 2021 and game_date.month >= 2
                for game_date in ingest_2020.GAME_DATES
            )
        )

    def test_dry_run_lists_timestamps_without_db_or_api_calls(self):
        output = io.StringIO()
        with (
            patch(
                "odds_pipeline.historical_schedule_ingestion.existing_snapshot_dates"
            ) as existing,
            patch(
                "odds_pipeline.historical_schedule_ingestion.fetch_and_store_historical_odds"
            ) as fetch,
            contextlib.redirect_stdout(output),
        ):
            ingest_2020.main(["--dry-run"])

        lines = output.getvalue().splitlines()
        self.assertEqual(lines[0], "2020-08-30T12:00:00Z")
        self.assertEqual(lines[-2], "2021-01-12T12:00:00Z")
        self.assertIn("77 dates listed; 77 currently eligible", lines[-1])
        self.assertIn("1540 credits", lines[-1])
        existing.assert_not_called()
        fetch.assert_not_called()

    @patch(
        "odds_pipeline.historical_schedule_ingestion.existing_snapshot_dates",
        return_value={date(2020, 8, 30), date(2020, 9, 4)},
    )
    @patch(
        "odds_pipeline.historical_schedule_ingestion.fetch_and_store_historical_odds"
    )
    def test_skips_dates_that_already_have_same_day_snapshots(
        self, fetch, existing
    ):
        ingest_2020.ingest_2020()

        existing.assert_called_once_with(list(ingest_2020.GAME_DATES))
        self.assertEqual(fetch.call_count, len(ingest_2020.GAME_DATES) - 2)
        fetch.assert_has_calls(
            [
                call("2020-09-05T12:00:00Z"),
                call("2020-09-06T12:00:00Z"),
            ]
        )

    @patch("odds_pipeline.historical_schedule_ingestion.existing_snapshot_dates")
    @patch(
        "odds_pipeline.historical_schedule_ingestion.fetch_and_store_historical_odds"
    )
    def test_force_requests_dates_without_database_skip_check(
        self, fetch, existing
    ):
        ingest_2020.main(["--force"])

        existing.assert_not_called()
        self.assertEqual(fetch.call_count, len(ingest_2020.GAME_DATES))


if __name__ == "__main__":
    unittest.main()
