import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import evaluate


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


if __name__ == "__main__":
    unittest.main()
