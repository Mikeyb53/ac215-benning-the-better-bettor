import contextlib
import io
import unittest
from datetime import date
from unittest.mock import patch

from odds_pipeline import (
    ingest_2021,
    ingest_2022,
    ingest_2023,
    ingest_2024,
    ingest_2025,
    ingest_2026,
)
from odds_pipeline.historical_schedule_ingestion import ingest_schedule


class YearScheduleTests(unittest.TestCase):
    def test_2021_through_2024_schedules_include_postseason_dates(self):
        schedules = (
            (ingest_2021.GAME_DATES, 81, date(2021, 8, 28), date(2022, 1, 11)),
            (ingest_2022.GAME_DATES, 80, date(2022, 8, 27), date(2023, 1, 10)),
            (ingest_2023.GAME_DATES, 82, date(2023, 8, 26), date(2024, 1, 9)),
            (ingest_2024.GAME_DATES, 92, date(2024, 8, 24), date(2025, 1, 21)),
        )
        for game_dates, count, first_date, last_date in schedules:
            with self.subTest(first_date=first_date):
                self.assertEqual(len(game_dates), count)
                self.assertEqual(game_dates[0], first_date)
                self.assertEqual(game_dates[-1], last_date)
                self.assertEqual(tuple(sorted(set(game_dates))), game_dates)

    def test_2025_schedule_includes_postseason_championship(self):
        self.assertEqual(len(ingest_2025.GAME_DATES), 91)
        self.assertEqual(ingest_2025.GAME_DATES[0], date(2025, 8, 23))
        self.assertEqual(ingest_2025.GAME_DATES[-1], date(2026, 1, 20))

    def test_2026_schedule_contains_dates_configured_through_october_11(self):
        self.assertEqual(len(ingest_2026.GAME_DATES), 26)
        self.assertEqual(ingest_2026.GAME_DATES[0], date(2026, 8, 29))
        self.assertEqual(ingest_2026.GAME_DATES[-1], date(2026, 10, 11))

    def test_year_dry_runs_do_not_query_database_or_odds_api(self):
        output = io.StringIO()
        year_modules = (
            ingest_2021,
            ingest_2022,
            ingest_2023,
            ingest_2024,
            ingest_2025,
            ingest_2026,
        )
        with (
            patch(
                "odds_pipeline.historical_schedule_ingestion.existing_snapshot_dates"
            ) as existing,
            patch(
                "odds_pipeline.historical_schedule_ingestion.fetch_and_store_historical_odds"
            ) as fetch,
            contextlib.redirect_stdout(output),
        ):
            for year_module in year_modules:
                year_module.main(["--dry-run"])

        summary_lines = [
            line for line in output.getvalue().splitlines() if "dates listed;" in line
        ]
        self.assertEqual(len(summary_lines), len(year_modules))
        for module, summary in zip(year_modules, summary_lines, strict=True):
            self.assertIn(f"{len(module.GAME_DATES)} dates listed;", summary)
        existing.assert_not_called()
        fetch.assert_not_called()

    @patch(
        "odds_pipeline.historical_schedule_ingestion.existing_snapshot_dates",
        return_value=set(),
    )
    @patch(
        "odds_pipeline.historical_schedule_ingestion.fetch_and_store_historical_odds"
    )
    def test_future_dates_are_deferred_even_with_force(self, fetch, existing):
        ingest_schedule(
            "future",
            (date(2999, 1, 1),),
            force=True,
        )

        existing.assert_not_called()
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
