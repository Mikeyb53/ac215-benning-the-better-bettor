import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

HAS_KFP = importlib.util.find_spec("kfp") is not None


@unittest.skipUnless(HAS_KFP, "needs the pipeline group: uv run --group pipeline ...")
class PipelineTests(unittest.TestCase):
    def compile(self) -> dict:
        import yaml

        import pipeline
        with TemporaryDirectory() as d:
            template = Path(d) / "pipeline.yaml"
            pipeline.main(["--image", "example/trainer:abc123", "--compile-only", "--template", str(template)])
            return yaml.safe_load(template.read_text())

    def test_four_steps_in_order(self):
        tasks = self.compile()["root"]["dag"]["tasks"]
        self.assertEqual({n: sorted(t.get("dependentTasks", [])) for n, t in tasks.items()},
                         {"prepare": [], "train": ["prepare"], "backtest": ["prepare", "train"],
                          "evaluate": ["backtest", "prepare", "train"]})

    def test_each_step_runs_its_script_in_the_given_image(self):
        executors = self.compile()["deploymentSpec"]["executors"]
        for step in ("prepare", "train", "backtest", "evaluate"):
            container = executors[f"exec-{step}"]["container"]
            self.assertEqual(container["image"], "example/trainer:abc123")
            self.assertEqual(container["command"], ["python", f"{step}.py"])
            self.assertTrue(Path(__file__).resolve().parents[1].joinpath(f"{step}.py").exists())

    def test_the_model_trains_without_the_backtest_season(self):
        args = self.compile()["deploymentSpec"]["executors"]["exec-train"]["container"]["args"]
        self.assertEqual(args[args.index("--split") + 1], "season")
        self.assertEqual(args[args.index("--test-season") + 1], "{{$.inputs.parameters['season']}}")

    def test_evaluate_scores_production_on_the_prepared_data(self):
        args = self.compile()["deploymentSpec"]["executors"]["exec-evaluate"]["container"]["args"]
        for flag, name in (("--team-games-uri", "team_games.csv"), ("--games-uri", "games.csv")):
            self.assertIn(f"/{name}", str(args[args.index(flag) + 1]))
        self.assertIn("--report-dir", args)

    def test_prepare_can_add_the_apps_recent_team_games(self):
        compiled = self.compile()
        args = compiled["deploymentSpec"]["executors"]["exec-prepare"]["container"]["args"]
        self.assertIn("--recent-team-games-uri", args)
        params = compiled["root"]["inputDefinitions"]["parameters"]
        self.assertEqual(params["recent_team_games_uri"].get("defaultValue"), "")

    def test_fresh_data_and_production_are_never_cached(self):
        tasks = self.compile()["root"]["dag"]["tasks"]
        self.assertFalse(tasks["prepare"]["cachingOptions"].get("enableCache", False))
        self.assertFalse(tasks["evaluate"]["cachingOptions"].get("enableCache", False))


if __name__ == "__main__":
    unittest.main()
