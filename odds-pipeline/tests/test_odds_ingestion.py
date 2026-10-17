import argparse
import os
import unittest
from unittest.mock import MagicMock, patch

from odds_pipeline import odds_ingestion


class FetchAndStoreHistoricalOddsTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {"ODDS_API_KEY": "test-api-key", "DATABASE_URL": "postgresql://test"},
        clear=True,
    )
    @patch("odds_pipeline.odds_ingestion.execute_values")
    @patch("odds_pipeline.odds_ingestion.psycopg2.connect")
    @patch("odds_pipeline.odds_ingestion.requests.get")
    def test_writes_reference_and_odds_rows_to_game_tracker(
        self, mock_get, mock_connect, mock_execute_values
    ):
        response = MagicMock()
        response.ok = True
        response.json.return_value = {
            "timestamp": "2025-11-01T12:00:00Z",
            "data": [
                {
                    "home_team": "Harvard",
                    "away_team": "Yale",
                    "commence_time": "2026-01-01T17:00:00Z",
                    "bookmakers": [
                        {
                            "key": "example_book",
                            "title": "Example Book",
                            "markets": [
                                {
                                    "key": "spreads",
                                    "outcomes": [
                                        {"name": "Harvard", "point": -3.5, "price": -110},
                                        {"name": "Yale", "point": 3.5, "price": -110},
                                    ],
                                },
                                {
                                    "key": "h2h",
                                    "outcomes": [
                                        {"name": "Harvard", "price": -150},
                                        {"name": "Yale", "price": 130},
                                    ],
                                },
                            ],
                        }
                    ],
                }
            ],
        }
        mock_get.return_value = response

        odds_ingestion.fetch_and_store_historical_odds("2025-11-01T07:00:00-05:00")

        mock_get.assert_called_once_with(
            odds_ingestion.API_URL,
            params={
                "api_key": "test-api-key",
                "regions": "us",
                "markets": "spreads,h2h",
                "oddsFormat": "american",
                "dateFormat": "iso",
                "date": "2025-11-01T12:00:00Z",
            },
            timeout=odds_ingestion.REQUEST_TIMEOUT_SECONDS,
        )
        cursor = mock_connect.return_value.cursor.return_value.__enter__.return_value
        cursor.execute.assert_called_once()
        self.assertIn("game_tracker.sports", cursor.execute.call_args.args[0])
        self.assertEqual(cursor.execute.call_args.args[1][0], odds_ingestion.SPORT)
        self.assertEqual(mock_execute_values.call_count, 3)
        executed_sql = [item.args[1] for item in mock_execute_values.call_args_list]
        self.assertIn("game_tracker.bookmakers", executed_sql[0])
        self.assertIn("game_tracker.games", executed_sql[1])
        self.assertIn("game_tracker.market_snapshots", executed_sql[2])
        self.assertEqual(
            mock_execute_values.call_args_list[1].args[2][0][4],
            "2026-01-01T17:00:00Z",
        )
        self.assertEqual(
            mock_execute_values.call_args_list[0].args[2],
            [("example_book", "Example Book")],
        )
        self.assertEqual(
            mock_execute_values.call_args_list[2].args[2][0][3:],
            (-3.5, -110, 3.5, -110, -150, 130),
        )
        mock_connect.assert_called_once_with("postgresql://test")
        mock_connect.return_value.close.assert_called_once_with()

    @patch.dict(os.environ, {}, clear=True)
    def test_requires_api_key_before_request(self):
        with (
            patch(
                "odds_pipeline.odds_ingestion.Path.read_text",
                side_effect=FileNotFoundError,
            ) as read_secrets,
            patch("odds_pipeline.odds_ingestion.requests.get") as mock_get,
        ):
            with self.assertRaisesRegex(ValueError, "ODDS_API_KEY"):
                odds_ingestion.fetch_and_store_historical_odds(
                    "2025-11-01T12:00:00Z"
                )
            mock_get.assert_not_called()
            read_secrets.assert_called_once()

    @patch.dict(os.environ, {}, clear=True)
    @patch(
        "odds_pipeline.odds_ingestion.Path.read_text",
        return_value='{"the_odds_api_key": "paid-key-from-json"}',
    )
    def test_loads_api_key_from_secrets_json_when_environment_is_unset(
        self, read_secrets
    ):
        self.assertEqual(odds_ingestion._get_api_key(), "paid-key-from-json")
        read_secrets.assert_called_once_with(encoding="utf-8")

    @patch.dict(
        os.environ,
        {"ODDS_API_KEY": "environment-key"},
        clear=True,
    )
    @patch("odds_pipeline.odds_ingestion.Path.read_text")
    def test_environment_key_overrides_secrets_json(self, read_secrets):
        self.assertEqual(odds_ingestion._get_api_key(), "environment-key")
        read_secrets.assert_not_called()

    @patch.dict(
        os.environ,
        {"ODDS_API_KEY": "secret-token", "DATABASE_URL": "postgresql://test"},
        clear=True,
    )
    @patch("odds_pipeline.odds_ingestion.psycopg2.connect")
    @patch("odds_pipeline.odds_ingestion.requests.get")
    def test_http_error_does_not_expose_api_key(self, mock_get, mock_connect):
        response = MagicMock()
        response.ok = False
        response.status_code = 422
        response.json.return_value = {
            "message": "Invalid request for API key secret-token."
        }
        mock_get.return_value = response

        with self.assertRaisesRegex(
            RuntimeError, "HTTP 422: Invalid request for API key \\[redacted\\]"
        ) as raised:
            odds_ingestion.fetch_and_store_historical_odds("2025-11-01T12:00:00Z")

        self.assertNotIn("secret-token", str(raised.exception))
        mock_connect.assert_not_called()

    def test_cli_timestamp_requires_timezone(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            odds_ingestion._parse_snapshot_timestamp("2025-11-01T12:00:00")

        self.assertEqual(
            odds_ingestion._parse_snapshot_timestamp("2025-11-01T12:00:00Z"),
            "2025-11-01T12:00:00Z",
        )
        self.assertEqual(
            odds_ingestion._parse_snapshot_timestamp("2025-11-01T07:00:00-05:00"),
            "2025-11-01T12:00:00Z",
        )


if __name__ == "__main__":
    unittest.main()
