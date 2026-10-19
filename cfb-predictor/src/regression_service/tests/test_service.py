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


if __name__ == "__main__":
    unittest.main()