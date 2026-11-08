import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import joblib
import numpy as np
import pandas as pd

import train

REAL_DATA = Path(__file__).resolve().parents[3] / "training" / "complete_df.csv"


def team_games(seasons=(2023, 2024, 2025), per_season=40, seed=0) -> pd.DataFrame:
    """Small stand-in for complete_df.csv: identifiers, three stats, and points that depend on them."""
    rng = np.random.default_rng(seed)
    n = len(seasons) * per_season
    ppa, success, plays = rng.normal(0.1, 0.2, n), rng.uniform(0.3, 0.6, n), rng.integers(50, 90, n)
    return pd.DataFrame({
        "GameId": np.arange(n), "Season": np.repeat(seasons, per_season), "SeasonType": "regular",
        "Week": rng.integers(1, 14, n), "Team": [f"Team {i % 10}" for i in range(n)],
        "Opponent": [f"Team {(i + 1) % 10}" for i in range(n)],
        "Offense Ppa": ppa, "Offense SuccessRate": success, "Offense Plays": plays,
        "Conference": "SEC",
        "points_scored": 20 + 40 * ppa + 30 * success + rng.normal(0, 2, n),
    })


class TrainTests(unittest.TestCase):
    def run_main(self, csv: Path, out: Path, *extra) -> dict:
        return train.main(["--data-uri", str(csv), "--output-dir", str(out), "--wandb-mode", "disabled", *extra])

    def test_feature_columns_match_how_the_regression_service_builds_inputs(self):
        df = team_games()
        # predictor.py: drop the same columns, then take every column after "Team"
        served = list(df.drop(columns=[c for c in train.EXCLUDE_COLS if c in df.columns]).columns[1:])
        self.assertEqual(train.feature_columns(df), served)
        self.assertEqual(served, ["Offense Ppa", "Offense SuccessRate", "Offense Plays"])

    @unittest.skipUnless(REAL_DATA.exists(), "needs cfb-predictor/training/complete_df.csv")
    def test_real_training_data_has_the_68_served_features(self):
        df = pd.read_csv(REAL_DATA, nrows=50)
        served = list(df.drop(columns=[c for c in train.EXCLUDE_COLS if c in df.columns]).columns[1:])
        self.assertEqual(train.feature_columns(df), served)
        self.assertEqual(len(served), 68)

    def test_season_split_holds_out_the_test_season(self):
        args = train.parse_args(["--data-uri", "x.csv", "--test-season", "2025"])
        tr, te = train.split(team_games(), args)
        self.assertEqual(sorted(tr["Season"].unique()), [2023, 2024])
        self.assertEqual(sorted(te["Season"].unique()), [2025])

    def test_season_split_rejects_a_missing_test_season(self):
        args = train.parse_args(["--data-uri", "x.csv", "--test-season", "2030"])
        with self.assertRaises(SystemExit):
            train.split(team_games(), args)

    def test_main_writes_a_loadable_model_and_its_metadata(self):
        with TemporaryDirectory() as d:
            csv, out = Path(d) / "games.csv", Path(d) / "out"
            team_games().to_csv(csv, index=False)
            metrics = self.run_main(csv, out)

            self.assertEqual(sorted(p.name for p in out.iterdir()),
                             ["feature_columns.json", "metrics.json", "model.joblib"])
            cols = json.loads((out / "feature_columns.json").read_text())
            model = joblib.load(out / "model.joblib")
            self.assertEqual(model.n_features_in_, len(cols))
            saved = json.loads((out / "metrics.json").read_text())
            self.assertEqual(saved["config"]["test_rows"], 40)
            self.assertEqual(len(saved["config"]["data_sha256"]), 64)
        self.assertLess(metrics["test/mae"], 6)          # points follow the stats closely in this data
        self.assertEqual(set(metrics), {f"{s}/{m}" for s in ("train", "test") for m in ("mae", "rmse", "r2", "residual_sd")})

    def test_same_data_and_seed_give_the_same_metrics(self):
        with TemporaryDirectory() as d:
            csv = Path(d) / "games.csv"
            team_games().to_csv(csv, index=False)
            first = self.run_main(csv, Path(d) / "a", "--model", "rf", "--n-estimators", "20")
            second = self.run_main(csv, Path(d) / "b", "--model", "rf", "--n-estimators", "20")
        # the forest trains on every CPU core, so sums can differ in the last few digits
        for key in first:
            self.assertAlmostEqual(first[key], second[key], places=9)


if __name__ == "__main__":
    unittest.main()
