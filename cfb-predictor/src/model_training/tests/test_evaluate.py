import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import backtest
import evaluate
import train
from test_backtest import season_of_games


def write_run(folder: Path, test_mae=4.84, margin_mae=13.5, season=2025, model_weight=0.0, margin_sd=17.05,
              marker="new"):
    """The files train.py and backtest.py write, with just the fields evaluate.py reads."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "model.joblib").write_bytes(marker.encode())
    (folder / "feature_columns.json").write_text("[]")
    (folder / "metrics.json").write_text(json.dumps({
        "metrics": {"test/mae": test_mae}, "config": {"test_season": season, "git_sha": marker}}))
    (folder / "calibration.json").write_text(json.dumps({
        "home_field_pts": 3.65, "margin_sd": margin_sd, "model_weight": model_weight, "season": season}))
    (folder / "backtest_report.json").write_text(json.dumps({
        "season": season, "accuracy": {"calibrated": {"model_margin_mae": margin_mae}}}))
    return folder


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.prod = self.d / "production"

    def run_main(self, run: Path, *extra) -> dict:
        return evaluate.main(["--model-dir", str(run), "--backtest-dir", str(run), "--production-dir", str(self.prod),
                              "--output-dir", str(self.d / "evaluation"), "--wandb-mode", "disabled", *extra])

    def test_first_model_is_promoted_with_a_warning_when_the_weight_is_zero(self):
        decision = self.run_main(write_run(self.d / "run1"))
        self.assertTrue(decision["promote"])
        self.assertEqual(len(decision["warnings"]), 1)
        self.assertEqual((self.prod / "model.joblib").read_bytes(), b"new")
        promotion = json.loads((self.prod / "promotion.json").read_text())
        self.assertEqual(promotion["checks"][1]["name"], "first_model")
        self.assertTrue((self.d / "evaluation" / "decision.json").exists())

    def test_a_better_model_replaces_production_and_the_old_one_is_archived(self):
        self.run_main(write_run(self.d / "run1", marker="old"))
        decision = self.run_main(write_run(self.d / "run2", test_mae=4.70, margin_mae=13.2, marker="new"))
        self.assertTrue(decision["promote"])
        self.assertEqual((self.prod / "model.joblib").read_bytes(), b"new")
        archived = Path(decision["archived_previous_to"])
        self.assertEqual((archived / "model.joblib").read_bytes(), b"old")
        self.assertTrue((archived / "promotion.json").exists())

    def test_a_worse_model_is_rejected_and_production_is_untouched(self):
        self.run_main(write_run(self.d / "run1", marker="old"))
        decision = self.run_main(write_run(self.d / "run2", test_mae=4.95, margin_mae=13.4, marker="new"))
        self.assertFalse(decision["promote"])
        failed = [c["name"] for c in decision["checks"] if not c["passed"]]
        self.assertEqual(failed, ["test_mae"])
        self.assertEqual((self.prod / "model.joblib").read_bytes(), b"old")

    def test_small_differences_within_the_tolerance_pass(self):
        self.run_main(write_run(self.d / "run1", marker="old"))
        decision = self.run_main(write_run(self.d / "run2", test_mae=4.88, margin_mae=13.54))
        self.assertTrue(decision["promote"])

    def test_runs_with_different_holdout_seasons_skip_the_mae_comparison(self):
        self.run_main(write_run(self.d / "run1", marker="old"))
        decision = self.run_main(write_run(self.d / "run2", test_mae=6.0, margin_mae=15.0, season=2026))
        self.assertTrue(decision["promote"])
        self.assertIn("not compared", decision["checks"][1]["detail"])

    def test_broken_calibration_is_rejected_even_as_the_first_model(self):
        decision = self.run_main(write_run(self.d / "run1", margin_sd=2.0))
        self.assertFalse(decision["promote"])
        self.assertFalse((self.prod / "model.joblib").exists())

    def test_a_dry_run_decides_without_copying(self):
        decision = self.run_main(write_run(self.d / "run1"), "--promote", "no")
        self.assertTrue(decision["passed_checks"])
        self.assertFalse(decision["promote"])
        self.assertFalse(self.prod.exists())

    def test_missing_candidate_files_stop_the_run(self):
        with self.assertRaises(SystemExit):
            self.run_main(self.d / "nothing-here")


class HeadToHeadTests(unittest.TestCase):
    """Real (small) models: production is scored on the candidate's held-out data."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.prod = self.d / "production"
        # The small league's margins are far tighter than real football's, so its calibration
        # would fail the sanity ranges; these tests are about the head-to-head checks.
        patcher = mock.patch.object(evaluate, "SANE", {k: (-1e9, 1e9) for k in evaluate.SANE})
        patcher.start()
        self.addCleanup(patcher.stop)
        stats, games = season_of_games(seasons=(2023, 2024, 2025))
        stats.to_csv(self.d / "stats.csv", index=False)
        games.to_csv(self.d / "games.csv", index=False)

    def trained(self, name: str, n_estimators: int, test_season: int = 2025) -> tuple[Path, Path]:
        model, results = self.d / name / "model", self.d / name / "results"
        train.main(["--data-uri", str(self.d / "stats.csv"), "--output-dir", str(model), "--test-season",
                    str(test_season), "--n-estimators", str(n_estimators), "--wandb-mode", "disabled"])
        backtest.main(["--team-games-uri", str(self.d / "stats.csv"), "--games-uri", str(self.d / "games.csv"),
                       "--model-dir", str(model), "--season", str(test_season), "--output-dir", str(results),
                       "--n-samples", "50", "--wandb-mode", "disabled"])
        return model, results

    def judge(self, run: tuple[Path, Path], *extra) -> dict:
        model, results = run
        return evaluate.main(["--model-dir", str(model), "--backtest-dir", str(results),
                              "--production-dir", str(self.prod), "--team-games-uri", str(self.d / "stats.csv"),
                              "--games-uri", str(self.d / "games.csv"), "--n-samples", "50",
                              "--output-dir", str(self.d / "evaluation"), "--wandb-mode", "disabled", *extra])

    def test_a_stronger_challenger_beats_the_champion_on_the_same_games(self):
        self.judge(self.trained("weak", n_estimators=2))
        decision = self.judge(self.trained("strong", n_estimators=60),
                              "--report-dir", str(self.d / "report"))
        self.assertTrue(decision["promote"])
        test_mae, margin_mae = decision["checks"][1], decision["checks"][2]
        self.assertIn("head to head on the same 80 team-games of 2025", test_mae["detail"])   # 2 rows a game
        self.assertIn("head to head on the same 25 games of 2025", margin_mae["detail"])
        self.assertLess(test_mae["candidate"], test_mae["production"])
        self.assertTrue((self.d / "report" / "decision.json").exists())

    def test_a_weaker_challenger_is_rejected(self):
        self.judge(self.trained("strong", n_estimators=60))
        decision = self.judge(self.trained("weak", n_estimators=2))
        self.assertFalse(decision["promote"])
        self.assertIn("test_mae", [c["name"] for c in decision["checks"] if not c["passed"]])

    def test_the_same_model_ties_and_passes(self):
        self.judge(self.trained("first", n_estimators=20))
        decision = self.judge(self.trained("again", n_estimators=20))
        self.assertTrue(decision["promote"])
        self.assertEqual(decision["checks"][1]["candidate"], decision["checks"][1]["production"])

    def test_a_champion_that_trained_on_the_held_out_season_is_not_compared_head_to_head(self):
        self.judge(self.trained("later", n_estimators=20, test_season=2025))
        decision = self.judge(self.trained("earlier", n_estimators=20, test_season=2024))
        self.assertIn("not compared", decision["checks"][1]["detail"])


if __name__ == "__main__":
    unittest.main()
