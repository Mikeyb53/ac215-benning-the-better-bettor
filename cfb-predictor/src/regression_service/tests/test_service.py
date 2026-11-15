import unittest
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
from fastapi import HTTPException

import main


class RegressionServiceTests(unittest.TestCase):
    def setUp(self):
        self.frame = pd.DataFrame({
            "Season": [2026, 2026],
            "Team": ["Ohio State", "Michigan"],
        })
        self.request = main.PredictRequest(home_team="Ohio State", away_team="Michigan", season=2026)

    def test_health(self):
        self.assertEqual(main.health(), {"status": "ok"})

    def test_predict_returns_scores_ranges_and_plot(self):
        figure = Mock()
        figure.savefig.side_effect = lambda buffer, **kwargs: buffer.write(b"png")
        with (
            patch.object(main, "_load_df", return_value=self.frame),
            patch.object(main, "build_matchup_distributions", return_value=(np.array([20, 30]), np.array([10, 16]), figure)),
            patch.object(main.plt, "close"),
        ):
            result = main.predict(self.request)

        self.assertEqual(result["home_score"], 25.0)
        self.assertEqual(result["away_score"], 13.0)
        self.assertEqual(result["home_range_50"], [22.5, 27.5])
        self.assertTrue(result["plot_png_base64"])

    def test_predict_rejects_unavailable_season(self):
        request = self.request.model_copy(update={"season": 2025})
        with patch.object(main, "_load_df", return_value=self.frame):
            with self.assertRaises(HTTPException) as raised:
                main.predict(request)
        self.assertEqual(raised.exception.status_code, 400)

    def test_predict_rejects_unknown_team(self):
        request = self.request.model_copy(update={"away_team": "Unknown U"})
        with patch.object(main, "_load_df", return_value=self.frame):
            with self.assertRaises(HTTPException) as raised:
                main.predict(request)
        self.assertEqual(raised.exception.status_code, 404)

    def test_predict_propagates_missing_data_error(self):
        missing_data = HTTPException(status_code=503, detail="missing data")
        with patch.object(main, "_load_df", side_effect=missing_data):
            with self.assertRaises(HTTPException) as raised:
                main.predict(self.request)
        self.assertEqual(raised.exception.status_code, 503)

    def test_predict_batch_skips_games_with_unknown_teams(self):
        request = main.BatchRequest(season=2026, games=[
            {"home_team": "Ohio State", "away_team": "Michigan"},
            {"home_team": "Ohio State", "away_team": "Unknown U"},
        ])
        with (
            patch.object(main, "_load_df", return_value=self.frame),
            patch.object(main, "predict_matchup", return_value=(np.array([20, 30]), np.array([10, 16]))) as predict,
        ):
            result = main.predict_batch(request)

        predict.assert_called_once()
        self.assertEqual(result["predictions"][0]["home_score"], 25.0)
        self.assertNotIn("plot_png_base64", result["predictions"][0])
        self.assertEqual(result["skipped"][0]["away_team"], "Unknown U")

    def test_predict_batch_skips_games_without_opponent_data(self):
        # Early season: Arkansas's only game was against an FCS team, which has no row in the data,
        # so there's nothing to pair with Alabama's games. That game is skipped, not a 500.
        frame = pd.DataFrame({
            "Team": ["Alabama", "Georgia", "Arkansas"],
            "GameId": [2, 2, 1],
            "Season": [2026, 2026, 2026],
            "yards": [400.0, 350.0, 300.0],
            "turnovers": [1.0, 2.0, 0.0],
        })
        request = main.BatchRequest(season=2026, games=[
            {"home_team": "Alabama", "away_team": "Arkansas"},
            {"home_team": "Alabama", "away_team": "Georgia"},
        ])
        model = Mock()
        model.predict.side_effect = lambda inputs: np.full(len(inputs), 24.0)
        with patch.object(main, "_load_df", return_value=frame), patch("predictor.load_model", return_value=model):
            result = main.predict_batch(request)
            with self.assertRaises(HTTPException) as raised:
                main.predict(main.PredictRequest(home_team="Alabama", away_team="Arkansas", season=2026,
                                                 include_plot=False))

        self.assertEqual([p["away_team"] for p in result["predictions"]], ["Georgia"])
        self.assertEqual(result["skipped"][0]["away_team"], "Arkansas")
        self.assertIn("Arkansas", result["skipped"][0]["reason"])
        self.assertEqual(raised.exception.status_code, 404)

    def test_predictions_are_reproducible(self):
        import predictor
        frame = pd.DataFrame({
            "Team": ["Alabama", "Georgia", "Georgia", "Auburn"],
            "GameId": [1, 1, 2, 2],
            "Season": [2026] * 4,
            "yards": [400.0, 350.0, 300.0, 420.0],
            "turnovers": [1.0, 2.0, 0.0, 3.0],
        })
        model = Mock()
        model.predict.side_effect = lambda inputs: inputs.sum(axis=1).to_numpy()
        with patch("predictor.load_model", return_value=model):
            first = predictor.predict_matchup(frame, "Alabama", "Georgia")
            again = predictor.predict_matchup(frame, "Alabama", "Georgia")
        np.testing.assert_array_equal(first[0], again[0])
        np.testing.assert_array_equal(first[1], again[1])


if __name__ == "__main__":
    unittest.main()
