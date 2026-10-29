"""Trains the points-scored model used by the regression service, tracked in Weights & Biases.
Runs the same way on a laptop and as a Vertex AI custom job:

  python train.py --data-uri ../../training/complete_df.csv --output-dir outputs --wandb-mode offline
  python train.py --data-uri gs://BUCKET/data/complete_df.csv --output-dir gs://BUCKET/models/RUN_ID \
                  --wandb-secret projects/PROJECT/secrets/wandb-api-key/versions/latest

Each row of the data is one team in one game; the model predicts that team's points from
how it played (success rate, explosiveness, PPA, ...). The regression service then feeds it
Monte Carlo samples of a team's recent games to predict an upcoming score.
"""
import argparse
import hashlib
import io
import json
import os
import tempfile
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
import wandb
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import train_test_split

# Columns that identify a game rather than describe how a team played. The regression
# service (src/regression_service/predictor.py) drops the same ones before predicting.
EXCLUDE_COLS = ["GameId", "Season", "SeasonType", "Week", "Opponent", "Season_metrics", "Week_metrics",
                "SeasonType_metrics", "Conference", "Opponent_metrics", "points_scored"]
TARGET = "points_scored"


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data-uri", required=True, help="CSV of team-games: a local path or gs://bucket/path")
    p.add_argument("--output-dir", default=os.getenv("AIP_MODEL_DIR", "outputs"),
                   help="local folder or gs:// prefix for model.joblib, feature_columns.json, metrics.json")
    p.add_argument("--model", choices=["gb", "rf"], default="gb", help="gradient boosting or random forest")
    p.add_argument("--n-estimators", type=int, default=100)
    p.add_argument("--learning-rate", type=float, default=0.1, help="gradient boosting only")
    p.add_argument("--max-depth", type=int, default=None, help="default: 3 for gb, unlimited for rf")
    p.add_argument("--split", choices=["season", "random"], default="season",
                   help="season: train on seasons before --test-season, test on it; random: the notebook's 80/20")
    p.add_argument("--test-season", type=int, default=2025)
    p.add_argument("--test-size", type=float, default=0.2, help="random split only")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--wandb-project", default="better-bettor")
    p.add_argument("--wandb-entity", default=None, help="W&B team or user; default is your own account")
    p.add_argument("--wandb-mode", choices=["online", "offline", "disabled"], default="online")
    p.add_argument("--wandb-secret", default=None,
                   help="Secret Manager version holding the W&B API key (used when WANDB_API_KEY isn't set)")
    return p.parse_args(argv)


def _split_gs(uri: str) -> tuple[str, str]:
    bucket, _, path = uri.removeprefix("gs://").partition("/")
    return bucket, path.rstrip("/")


def read_bytes(uri: str) -> bytes:
    if uri.startswith("gs://"):
        from google.cloud import storage
        bucket, path = _split_gs(uri)
        return storage.Client().bucket(bucket).blob(path).download_as_bytes()
    return Path(uri).read_bytes()


def read_data(uri: str) -> tuple[pd.DataFrame, str]:
    """The dataset plus its sha256, so every run records exactly which data it saw."""
    data = read_bytes(uri)
    return pd.read_csv(io.BytesIO(data)), hashlib.sha256(data).hexdigest()


def save_outputs(files: dict[str, bytes], output_dir: str):
    if output_dir.startswith("gs://"):
        from google.cloud import storage
        bucket_name, prefix = _split_gs(output_dir)
        bucket = storage.Client().bucket(bucket_name)
        for name, data in files.items():
            bucket.blob(f"{prefix}/{name}" if prefix else name).upload_from_string(data)
    else:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (out / name).write_bytes(data)


def load_secret(env_var: str, secret: str | None):
    """On Vertex AI keys come from Secret Manager, so they never appear in the job's settings.
    A key already in the environment (a laptop run) wins."""
    if secret and not os.getenv(env_var):
        from google.cloud import secretmanager
        version = secretmanager.SecretManagerServiceClient().access_secret_version(name=secret)
        os.environ[env_var] = version.payload.data.decode().strip()


def load_wandb_key(secret: str | None):
    load_secret("WANDB_API_KEY", secret)


def feature_columns(df: pd.DataFrame) -> list[str]:
    """Every numeric column left after dropping identifiers and the target, in file order.
    The regression service builds its inputs the same way, so this order must not change."""
    features = df.drop(columns=[c for c in EXCLUDE_COLS if c in df.columns])
    return list(features.select_dtypes(include=[np.number, bool]).columns)


def split(df: pd.DataFrame, args) -> tuple[pd.DataFrame, pd.DataFrame]:
    if args.split == "random":
        return train_test_split(df, test_size=args.test_size, random_state=args.seed)
    train, test = df[df["Season"] < args.test_season], df[df["Season"] == args.test_season]
    if train.empty or test.empty:
        raise SystemExit(f"Season split needs seasons before and equal to {args.test_season}; "
                         f"the data has {sorted(df['Season'].unique().tolist())}")
    return train, test


def build_model(args):
    if args.model == "gb":
        return GradientBoostingRegressor(n_estimators=args.n_estimators, learning_rate=args.learning_rate,
                                         max_depth=args.max_depth or 3, random_state=args.seed)
    return RandomForestRegressor(n_estimators=args.n_estimators, max_depth=args.max_depth,
                                 random_state=args.seed, n_jobs=-1)


def evaluate(model, X: pd.DataFrame, y: pd.Series) -> dict:
    preds = model.predict(X)
    return {
        "mae": float(mean_absolute_error(y, preds)),
        "rmse": float(np.sqrt(mean_squared_error(y, preds))),
        "r2": float(r2_score(y, preds)),
        "residual_sd": float(np.std(y - preds)),
    }


def main(argv=None) -> dict:
    args = parse_args(argv)
    df, data_sha = read_data(args.data_uri)
    df = df.dropna(subset=[TARGET])
    cols = feature_columns(df)
    train, test = split(df, args)

    load_wandb_key(args.wandb_secret)
    run = wandb.init(project=args.wandb_project, entity=args.wandb_entity, mode=args.wandb_mode,
                     job_type="train", config={
                         **vars(args),
                         "data_sha256": data_sha,
                         "rows": len(df), "train_rows": len(train), "test_rows": len(test),
                         "n_features": len(cols),
                         "seasons": sorted(int(s) for s in df["Season"].unique()),
                         "git_sha": os.getenv("GIT_SHA", "unknown"),     # baked into the image at build time
                         "sklearn_version": sklearn.__version__,         # must match the regression service
                     })
    tracking = args.wandb_mode != "disabled"
    if args.wandb_mode == "online":      # W&B can only link input artifacts when online
        dataset = wandb.Artifact("cfb-team-games", type="dataset",
                                 metadata={"uri": args.data_uri, "sha256": data_sha, "rows": len(df)})
        if args.data_uri.startswith("gs://"):
            dataset.add_reference(args.data_uri)
        else:
            dataset.add_file(args.data_uri)
        run.use_artifact(dataset)

    model = build_model(args).fit(train[cols], train[TARGET])
    metrics = {f"train/{k}": v for k, v in evaluate(model, train[cols], train[TARGET]).items()}
    metrics |= {f"test/{k}": v for k, v in evaluate(model, test[cols], test[TARGET]).items()}
    run.log(metrics)
    print(json.dumps(metrics, indent=2))

    top = sorted(zip(cols, model.feature_importances_), key=lambda fi: -fi[1])[:20]
    table = wandb.Table(data=[[f, float(i)] for f, i in top], columns=["feature", "importance"])
    run.log({"feature_importance": wandb.plot.bar(table, "feature", "importance", title="Top 20 feature importances")})

    buf = io.BytesIO()
    joblib.dump(model, buf)
    files = {
        "model.joblib": buf.getvalue(),
        "feature_columns.json": json.dumps(cols, indent=2).encode(),
        "metrics.json": json.dumps({"metrics": metrics, "config": dict(run.config)}, indent=2, default=str).encode(),
    }
    save_outputs(files, args.output_dir)

    if tracking:
        artifact = wandb.Artifact(f"points-model-{args.model}", type="model",
                                  metadata={"output_dir": args.output_dir, **metrics})
        with tempfile.TemporaryDirectory() as d:
            save_outputs(files, d)
            artifact.add_dir(d)
            run.log_artifact(artifact)
    run.finish()
    return metrics


if __name__ == "__main__":
    main()
