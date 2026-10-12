import os
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

from odds_pipeline import score_ingestion


class FetchAndStoreScoresTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {"ODDS_API_KEY": "test-api-key", "DATABASE_URL": "postgresql://test"},
        clear=True,
    )
    @patch("odds_pipeline.score_ingestion.execute_values")
    @patch("odds_pipeline.score_ingestion.psycopg2.connect")
    @patch("odds_pipeline.score_ingestion.requests.get")
    def test_stores_games_and_scores_and_skips_upcoming_unscored_games(
        self, mock_get, mock_connect, mock_execute_values
    ):
        response = MagicMock()
        response.ok = True
        response.json.return_value = [
            {
                "home_team": "Harvard",
                "away_team": "Yale",
                "commence_time": "2026-10-10T17:00:00Z",
                "completed": True,
                "last_update": "2026-10-10T20:00:00Z",
                "scores": [
                    {"name": "Harvard", "score": "21"},
                    {"name": "Yale", "score": "14"},
                ],
            },
            {
                "home_team": "Brown",
                "away_team": "Dartmouth",
                "commence_time": "2026-10-17T17:00:00Z",
                "completed": False,
                "scores": None,
            },
        ]
        mock_get.return_value = response

        score_ingestion.fetch_and_store_scores()

        mock_get.assert_called_once_with(
            score_ingestion.API_URL,
            params={"api_key": "test-api-key", "daysFrom": 3, "dateFormat": "iso"},
            timeout=score_ingestion.REQUEST_TIMEOUT_SECONDS,
        )
        cursor = mock_connect.return_value.cursor.return_value.__enter__.return_value
        cursor.execute.assert_called_once()
        self.assertIn("game_tracker.sports", cursor.execute.call_args.args[0])
        self.assertEqual(mock_execute_values.call_count, 2)
        self.assertIn(
            "game_tracker.games",
            mock_execute_values.call_args_list[0].args[1],
        )
        self.assertEqual(
            len(mock_execute_values.call_args_list[0].args[2]),
            2,
        )
        self.assertIn(
            "game_tracker.scores",
            mock_execute_values.call_args_list[1].args[1],
        )
        self.assertEqual(
            mock_execute_values.call_args_list[1].args[2],
            [
                (
                    score_ingestion.SPORT,
                    "Harvard",
                    "Yale",
                    "2026-10-10T17:00:00Z",
                    21,
                    14,
                    True,
                    "2026-10-10T20:00:00Z",
                )
            ],
        )
        mock_connect.assert_called_once_with("postgresql://test")
        mock_connect.return_value.close.assert_called_once_with()

    @patch.dict(
        os.environ,
        {"ODDS_API_KEY": "secret-token", "DATABASE_URL": "postgresql://test"},
        clear=True,
    )
    @patch("odds_pipeline.score_ingestion.psycopg2.connect")
    @patch("odds_pipeline.score_ingestion.requests.get")
    def test_api_error_redacts_key_and_does_not_open_database(
        self, mock_get, mock_connect
    ):
        response = MagicMock()
        response.ok = False
        response.status_code = 401
        response.json.return_value = {
            "message": "Invalid API key secret-token"
        }
        mock_get.return_value = response

        with self.assertRaisesRegex(
            RuntimeError, "HTTP 401: Invalid API key \\[redacted\\]"
        ) as raised:
            score_ingestion.fetch_and_store_scores()

        self.assertNotIn("secret-token", str(raised.exception))
        mock_connect.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch("odds_pipeline.score_ingestion.requests.get")
    def test_rejects_days_from_outside_api_range_before_request(self, mock_get):
        with self.assertRaisesRegex(ValueError, "from 1 to 3"):
            score_ingestion.fetch_and_store_scores(4)
        mock_get.assert_not_called()

    def test_cli_rejects_days_from_outside_api_range(self):
        with patch("sys.argv", ["score-ingestion", "--days-from", "4"]):
            with self.assertRaises(SystemExit):
                score_ingestion.main()

    @patch.dict(
        os.environ,
        {"CFBD_API_KEY": "cfbd-key", "DATABASE_URL": "postgresql://test"},
        clear=True,
    )
    @patch("odds_pipeline.score_ingestion.execute_values")
    @patch("odds_pipeline.score_ingestion.psycopg2.connect")
    @patch("odds_pipeline.score_ingestion.requests.get")
    def test_backfills_existing_game_by_team_alias_and_utc_date(
        self, mock_get, mock_connect, mock_execute_values
    ):
        select_connection = MagicMock()
        write_connection = MagicMock()
        mock_connect.side_effect = [select_connection, write_connection]
        select_cursor = select_connection.cursor.return_value.__enter__.return_value
        select_cursor.fetchall.return_value = [
            (
                "existing-game-id",
                "Baylor Bears",
                "UCF Knights",
                datetime.fromisoformat("2025-11-01T23:30:00+00:00"),
            )
        ]

        teams_response = MagicMock()
        teams_response.ok = True
        teams_response.json.return_value = [
            {"school": "Baylor", "mascot": "Bears", "alternateNames": []},
            {"school": "UCF", "mascot": "Knights", "alternateNames": ["Central Florida"]},
        ]
        games_response = MagicMock()
        games_response.ok = True
        games_response.json.return_value = [
            {
                "homeTeam": "Baylor",
                "awayTeam": "UCF",
                "startDate": "2025-11-02T01:00:00.000Z",
                "homePoints": 30,
                "awayPoints": 24,
                "completed": True,
            }
        ]
        mock_get.side_effect = [teams_response, games_response]

        score_ingestion.backfill_existing_scores_from_cfbd()

        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(
            mock_get.call_args_list[0].args,
            (f"{score_ingestion.CFBD_API_URL}/teams",),
        )
        self.assertEqual(
            mock_get.call_args_list[0].kwargs["headers"],
            {"Authorization": "Bearer cfbd-key"},
        )
        self.assertEqual(
            mock_get.call_args_list[1].kwargs["params"],
            {"year": 2025},
        )
        self.assertEqual(mock_connect.call_count, 2)
        self.assertEqual(mock_execute_values.call_count, 1)
        self.assertIn(
            "game_tracker.scores",
            mock_execute_values.call_args.args[1],
        )
        record = mock_execute_values.call_args.args[2][0]
        self.assertEqual(record[:4], ("existing-game-id", 30, 24, True))
        self.assertIsNotNone(record[4])

    def test_cfbd_aliases_expand_abbreviated_state_name(self):
        aliases = score_ingestion._build_cfbd_team_aliases(
            [
                {
                    "school": "San José State",
                    "mascot": "Spartans",
                    "alternateNames": ["San Jose St."],
                }
            ]
        )

        self.assertEqual(
            aliases[score_ingestion._normalize_team_name("San Jose State Spartans")],
            {"San José State"},
        )

    @patch.dict(os.environ, {"DATABASE_URL": "postgresql://test"}, clear=True)
    @patch("odds_pipeline.score_ingestion.psycopg2.connect")
    @patch("odds_pipeline.score_ingestion.requests.get")
    def test_historical_backfill_requires_cfbd_api_key(self, mock_get, mock_connect):
        with self.assertRaisesRegex(ValueError, "CFBD_API_KEY"):
            score_ingestion.backfill_existing_scores_from_cfbd()
        mock_get.assert_not_called()
        mock_connect.assert_not_called()

    def test_cli_rejects_days_from_with_cfbd_source(self):
        with patch(
            "sys.argv",
            ["score-ingestion", "--source", "cfbd", "--days-from", "2"],
        ):
            with self.assertRaises(SystemExit):
                score_ingestion.main()


if __name__ == "__main__":
    unittest.main()
