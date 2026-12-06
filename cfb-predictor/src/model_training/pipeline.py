"""The Vertex AI Pipeline: prepare -> train -> backtest -> evaluate, each step running one
of this folder's scripts in the trainer image.

  prepare   validates the training data (plus the app's newest team-games, if given), fetches
            the backtest season's games and lines
  train     trains the points model on the seasons before the backtest season (W&B-tracked)
  backtest  replays that season as the app would have, and calibrates the betting settings
  evaluate  scores production's model on the same held-out data, and promotes the new model
            and calibration to the production folder if they pass the checks

Each step passes its output folder to the next as a pipeline artifact, stored under the
pipeline root in GCS. Run it with scripts/run_pipeline.sh, which builds the image first;
`python pipeline.py --image IMAGE --compile-only` just writes the pipeline definition. The
weekly retraining workflow (.github/workflows/cfb-predictor-retrain.yml) runs it with --wait.
"""
import argparse
import json
import sys
from datetime import datetime, timezone

from kfp import compiler, dsl

PIPELINE_NAME = "better-bettor-training"


def build_pipeline(image: str):
    """The pipeline function, with every step running in `image` (tagged by git commit)."""

    def path(artifact, name: str):
        return dsl.ConcatPlaceholder([artifact.path, f"/{name}"])

    @dsl.container_component
    def prepare(team_games_uri: str, recent_team_games_uri: str, season: int, cfbd_secret: str,
                prepared: dsl.Output[dsl.Artifact]):
        return dsl.ContainerSpec(image=image, command=["python", "prepare.py"], args=[
            "--team-games-uri", team_games_uri, "--recent-team-games-uri", recent_team_games_uri,
            "--season", season, "--cfbd-secret", cfbd_secret, "--output-dir", prepared.path])

    @dsl.container_component
    def train(prepared: dsl.Input[dsl.Artifact], season: int, model_type: str, n_estimators: int,
              learning_rate: float, wandb_mode: str, wandb_secret: str, model: dsl.Output[dsl.Model]):
        return dsl.ContainerSpec(image=image, command=["python", "train.py"], args=[
            "--data-uri", path(prepared, "team_games.csv"), "--split", "season", "--test-season", season,
            "--model", model_type, "--n-estimators", n_estimators, "--learning-rate", learning_rate,
            "--wandb-mode", wandb_mode, "--wandb-secret", wandb_secret, "--output-dir", model.path])

    @dsl.container_component
    def backtest(prepared: dsl.Input[dsl.Artifact], model: dsl.Input[dsl.Model], season: int,
                 wandb_mode: str, wandb_secret: str, results: dsl.Output[dsl.Artifact]):
        return dsl.ContainerSpec(image=image, command=["python", "backtest.py"], args=[
            "--team-games-uri", path(prepared, "team_games.csv"), "--games-uri", path(prepared, "games.csv"),
            "--model-dir", model.path, "--season", season,
            "--wandb-mode", wandb_mode, "--wandb-secret", wandb_secret, "--output-dir", results.path])

    @dsl.container_component
    def evaluate(prepared: dsl.Input[dsl.Artifact], model: dsl.Input[dsl.Model], results: dsl.Input[dsl.Artifact],
                 production_dir: str, report_dir: str, promote: str, wandb_mode: str, wandb_secret: str,
                 decision: dsl.Output[dsl.Artifact]):
        return dsl.ContainerSpec(image=image, command=["python", "evaluate.py"], args=[
            "--model-dir", model.path, "--backtest-dir", results.path, "--production-dir", production_dir,
            "--team-games-uri", path(prepared, "team_games.csv"), "--games-uri", path(prepared, "games.csv"),
            "--report-dir", report_dir, "--promote", promote, "--wandb-mode", wandb_mode,
            "--wandb-secret", wandb_secret, "--output-dir", decision.path])

    @dsl.pipeline(name=PIPELINE_NAME, description="Prepare, train, backtest and evaluate the points model")
    def training_pipeline(
        team_games_uri: str,
        production_dir: str,
        cfbd_secret: str,
        wandb_secret: str,
        recent_team_games_uri: str = "",
        report_dir: str = "",
        season: int = 2025,
        model_type: str = "gb",
        n_estimators: int = 100,
        learning_rate: float = 0.1,
        wandb_mode: str = "online",
        promote: str = "yes",
    ):
        prep = prepare(team_games_uri=team_games_uri, recent_team_games_uri=recent_team_games_uri,
                       season=season, cfbd_secret=cfbd_secret)
        prep.set_caching_options(False)       # always fetch fresh games and lines
        trained = train(prepared=prep.outputs["prepared"], season=season, model_type=model_type,
                        n_estimators=n_estimators, learning_rate=learning_rate,
                        wandb_mode=wandb_mode, wandb_secret=wandb_secret)
        tested = backtest(prepared=prep.outputs["prepared"], model=trained.outputs["model"], season=season,
                          wandb_mode=wandb_mode, wandb_secret=wandb_secret)
        tested.set_cpu_limit("4").set_memory_limit("8G")
        judged = evaluate(prepared=prep.outputs["prepared"], model=trained.outputs["model"],
                          results=tested.outputs["results"], production_dir=production_dir,
                          report_dir=report_dir, promote=promote,
                          wandb_mode=wandb_mode, wandb_secret=wandb_secret)
        judged.set_caching_options(False)     # production may have changed since the last run
        judged.set_cpu_limit("4").set_memory_limit("8G")   # it replays the season again with production's model

    return training_pipeline


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--image", required=True, help="the trainer image every step runs in")
    p.add_argument("--project", default="bettor-project")
    p.add_argument("--region", default="us-central1")
    p.add_argument("--bucket", default="bettor-project-ml")
    p.add_argument("--service-account", default=None, help="default: bettor-trainer@PROJECT.iam.gserviceaccount.com")
    p.add_argument("--team-games-uri", default=None, help="default: gs://BUCKET/data/complete_df_2018_2025.csv")
    p.add_argument("--recent-team-games-uri", default="",
                   help="the app's newest team-games to add, e.g. gs://bettor-project-app-data/complete_df.csv")
    p.add_argument("--season", type=int, default=2025, help="the season to hold out and backtest")
    p.add_argument("--model", choices=["gb", "rf"], default="gb")
    p.add_argument("--n-estimators", type=int, default=100)
    p.add_argument("--learning-rate", type=float, default=0.1)
    p.add_argument("--wandb-mode", choices=["online", "offline", "disabled"], default="online")
    p.add_argument("--no-promote", action="store_true", help="evaluate, but leave production as it is")
    p.add_argument("--template", default="pipeline.yaml", help="where the compiled pipeline is written")
    p.add_argument("--compile-only", action="store_true", help="write the template and stop")
    p.add_argument("--wait", action="store_true",
                   help="wait for the run to finish, print the decision, and write it to --decision-file")
    p.add_argument("--decision-file", default="decision.json", help="with --wait: where the decision is written")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    compiler.Compiler().compile(build_pipeline(args.image), args.template)
    print(f"Compiled {args.template}")
    if args.compile_only:
        return

    from google.cloud import aiplatform
    secrets = f"projects/{args.project}/secrets"
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    report_dir = f"gs://{args.bucket}/runs/{run_id}"
    job = aiplatform.PipelineJob(
        project=args.project, location=args.region,
        display_name=f"{PIPELINE_NAME}-{run_id}", template_path=args.template,
        pipeline_root=f"gs://{args.bucket}/pipeline-root",
        parameter_values={
            "team_games_uri": args.team_games_uri or f"gs://{args.bucket}/data/complete_df_2018_2025.csv",
            "recent_team_games_uri": args.recent_team_games_uri,
            "report_dir": report_dir,
            "production_dir": f"gs://{args.bucket}/production",
            "cfbd_secret": f"{secrets}/cfbd-api-key/versions/latest",
            "wandb_secret": f"{secrets}/wandb-api-key/versions/latest",
            "season": args.season, "model_type": args.model, "n_estimators": args.n_estimators,
            "learning_rate": args.learning_rate, "wandb_mode": args.wandb_mode,
            "promote": "no" if args.no_promote else "yes",
        },
    )
    job.submit(service_account=args.service_account or f"bettor-trainer@{args.project}.iam.gserviceaccount.com")
    print("Submitted. Follow it in the console (Vertex AI > Pipelines):\n  https://console.cloud.google.com/"
          f"vertex-ai/locations/{args.region}/pipelines/runs/{job.name}?project={args.project}")
    if args.wait:
        job.wait()          # raises if the run failed
        decision = fetch_decision(report_dir)
        with open(args.decision_file, "w") as f:
            json.dump(decision, f, indent=2)
        print(json.dumps({k: decision[k] for k in ("promote", "passed_checks", "checks", "warnings")}, indent=2))


def fetch_decision(report_dir: str) -> dict:
    """The evaluate step's decision.json, which it also writes to the run's report folder."""
    from train import read_bytes
    try:
        return json.loads(read_bytes(f"{report_dir}/decision.json"))
    except Exception as e:
        sys.exit(f"The run finished but left no decision at {report_dir}/decision.json: {e}")


if __name__ == "__main__":
    main()
