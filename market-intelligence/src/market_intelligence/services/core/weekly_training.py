"""Reproducible CPU-only walk-forward calibration and paper Q-learning training."""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import platform

import numpy as np

from market_intelligence.domain.weekly_agent import (
    CONTEXTUAL_TS_ARTIFACT_SCHEMA, CONTEXTUAL_TS_STRATEGY_ID,
    DATA_VINTAGE_POLICY, build_training_result,
    compatible_contextual_ts_policy, walk_forward_margin_forecasts,
)

SCHEMA_VERSION = "weekly-risk-data-v1"


def _read(uri: str) -> bytes:
    if uri.startswith("gs://"):
        from google.cloud import storage
        bucket, _, path = uri.removeprefix("gs://").partition("/")
        if not bucket or not path:
            raise ValueError("input GCS URI must include a bucket and object path")
        return storage.Client().bucket(bucket).blob(path).download_as_bytes()
    return Path(uri).read_bytes()


def _write(uri: str, data: bytes):
    if uri.startswith("gs://"):
        from google.cloud import storage
        bucket, _, path = uri.removeprefix("gs://").partition("/")
        if not bucket or not path:
            raise ValueError("output GCS URI must include a bucket and object path")
        storage.Client().bucket(bucket).blob(path).upload_from_string(
            data, content_type="application/json", if_generation_match=0,
        )
        return
    target = Path(uri)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value


def read_dataset(uri: str) -> tuple[dict, str]:
    raw = _read(uri)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("unsupported_weekly_training_dataset_schema")
    games, quotes = data.get("games"), data.get("quotes")
    if not isinstance(games, list) or not isinstance(quotes, list):
        raise ValueError("dataset_requires_games_and_quotes_arrays")
    for row in games:
        if not isinstance(row, dict):
            raise ValueError("invalid_game_row")
        row["commence_time"] = _parse_time(row.get("commence_time"))
    for row in quotes:
        if not isinstance(row, dict):
            raise ValueError("invalid_quote_row")
        for field in ("commence_time", "quote_source_kickoff", "snapshot_timestamp"):
            row[field] = _parse_time(row.get(field))
    return data, hashlib.sha256(raw).hexdigest()


def _flatten_metrics(result: dict) -> dict[str, float]:
    metrics: dict[str, float] = {}
    calibrator = result.get("calibrator", {})
    probability_metrics = calibrator.get("probability_metrics", {})
    for market, sections in probability_metrics.items():
        if not isinstance(sections, dict):
            continue
        for strategy, values in sections.items():
            if not isinstance(values, dict):
                continue
            for name in ("brier", "log_loss", "ece"):
                value = values.get(name)
                if isinstance(value, (int, float)) and np.isfinite(value):
                    metrics[f"heldout/{market}/{strategy}/{name}"] = float(value)
    evaluation = result.get("evaluation", {})
    for strategy, values in evaluation.get("strategies", {}).items():
        for name in ("net_profit", "observed_weekly_cvar95_loss",
                     "observed_weekly_loss_exceedances", "max_drawdown",
                     "modeled_weekly_cvar95_loss", "stake_units"):
            value = values.get(name)
            if isinstance(value, (int, float)) and np.isfinite(value):
                metrics[f"heldout/{strategy}/{name}"] = float(value)
        lower = (values.get("week_block_uncertainty") or {}).get("lower_95")
        if isinstance(lower, (int, float)) and np.isfinite(lower):
            metrics[f"heldout/{strategy}/week_block_lower_95"] = float(lower)
    contextual = result.get("contextual_ts_policy") or {}
    for gate, passed in contextual.get("promotion_gates", {}).items():
        metrics[f"promotion/{CONTEXTUAL_TS_STRATEGY_ID}/{gate}"] = float(passed is True)
    risk_uncertainty = contextual.get("training_risk_uncertainty") or {}
    for metric, value in risk_uncertainty.items():
        if metric in {"mean_posterior_reward_std", "max_posterior_reward_std"} \
                and isinstance(value, (int, float)) and np.isfinite(value):
            metrics[f"training/{CONTEXTUAL_TS_STRATEGY_ID}/{metric}"] = float(value)
    return metrics


def _track_vertex(
    result: dict, *, project: str, region: str, experiment: str,
    run_name: str, dataset_uri: str, image_digest: str, seed: int, episodes: int,
):
    from google.cloud import aiplatform
    aiplatform.init(project=project, location=region)
    tracked_experiment = aiplatform.Experiment.get(
        experiment_name=experiment, project=project, location=region,
    )
    if tracked_experiment is None:
        tracked_experiment = aiplatform.Experiment.create(
            experiment_name=experiment,
            description="Research-only weekly paper betting model evaluation.",
            project=project, location=region,
        )
    aiplatform.init(project=project, location=region, experiment=experiment)
    aiplatform.start_run(run=run_name)
    try:
        aiplatform.log_params({
            "model_version": result.get("model_version", "unknown"),
            "status": result.get("status", "blocked"),
            "dataset_uri": dataset_uri,
            "dataset_sha256": result.get("source_dataset_sha256", "unknown"),
            "model_data_sha256": result.get("data_sha256", "unknown"),
            "image_digest": image_digest,
            "data_vintage_policy": result.get("data_vintage_policy", DATA_VINTAGE_POLICY),
            "algorithm": result.get("algorithm", "unknown"),
            "seed": seed, "q_learning_episodes": episodes,
            "contextual_ts_strategy_id": CONTEXTUAL_TS_STRATEGY_ID,
            "contextual_ts_artifact_schema": CONTEXTUAL_TS_ARTIFACT_SCHEMA,
            "contextual_ts_feedback": "full_information_outcome_assisted",
            "contextual_ts_status": (
                result.get("contextual_ts_policy") or {}
            ).get("status", "blocked"),
            "python": platform.python_version(), "numpy": np.__version__,
        })
        metrics = _flatten_metrics(result)
        if metrics:
            aiplatform.log_metrics(metrics)
    finally:
        aiplatform.end_run()


def train(
    input_uri: str, output_uri: str, *, seed: int = 42, episodes: int = 3000,
    image_digest: str = "local-unpinned",
    validation_report_uri: str | None = None,
    vertex_project: str | None = None, vertex_region: str = "us-east1",
    vertex_experiment: str | None = None, vertex_run_name: str | None = None,
) -> dict:
    data, dataset_hash = read_dataset(input_uri)
    if validation_report_uri:
        validation = json.loads(_read(validation_report_uri))
        if validation.get("source_dataset_sha256") != dataset_hash:
            raise ValueError("validated_dataset_changed_before_training")
    if bool(vertex_project) != bool(vertex_experiment):
        raise ValueError("vertex_project_and_experiment_must_be_set_together")
    forecasts = walk_forward_margin_forecasts(data["games"])
    result = build_training_result(
        forecasts, data["quotes"], seed=seed, episodes=episodes,
    )
    result.update({
        "schema_version": SCHEMA_VERSION,
        "source_dataset_sha256": dataset_hash,
        "source_as_of": data.get("as_of"),
        "source_counts": {
            "games": len(data["games"]), "quotes": len(data["quotes"]),
            "walk_forward_forecasts": len(forecasts),
        },
        "data_vintage_policy": DATA_VINTAGE_POLICY,
        "image_digest": image_digest,
        "dependencies": {
            "python": platform.python_version(), "numpy": np.__version__,
            "market_intelligence_version": "0.1.0",
        },
        "training_seed": seed, "q_learning_episodes": episodes,
        "available_strategy_ids": ["q_learning", CONTEXTUAL_TS_STRATEGY_ID],
        "default_strategy_id": "q_learning",
        "contextual_ts_artifact_schema": CONTEXTUAL_TS_ARTIFACT_SCHEMA,
    })
    result.setdefault("data_sha256", dataset_hash)
    result.setdefault("promotion_gates", {})
    result.setdefault("evaluation", {"weeks": 0, "evaluation_rows": 0, "strategies": {}})
    output = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    _write(output_uri, output)
    if vertex_project and vertex_experiment:
        _track_vertex(
            result, project=vertex_project, region=vertex_region,
            experiment=vertex_experiment,
            run_name=vertex_run_name or "weekly-risk-agent",
            dataset_uri=input_uri, image_digest=image_digest, seed=seed, episodes=episodes,
        )
    print(json.dumps({
        "status": result.get("status"),
        "reason": result.get("reason"),
        "source_dataset_sha256": dataset_hash,
        "data_sha256": result.get("data_sha256"),
        "image_digest": image_digest,
        "source_counts": result["source_counts"],
        "output_uri": output_uri,
    }, sort_keys=True))
    return result


def validate(input_uri: str, output_uri: str):
    data, digest = read_dataset(input_uri)
    forecasts = walk_forward_margin_forecasts(data["games"])
    validation = {
        "schema_version": SCHEMA_VERSION, "input_uri": input_uri,
        "source_dataset_sha256": digest, "source_as_of": data.get("as_of"),
        "source_counts": {
            "games": len(data["games"]), "quotes": len(data["quotes"]),
            "walk_forward_forecasts": len(forecasts),
        },
        "data_vintage_policy": DATA_VINTAGE_POLICY,
    }
    _write(output_uri, json.dumps(validation, sort_keys=True, allow_nan=False).encode())
    return validation


def verify(model_uri: str, output_uri: str):
    raw = _read(model_uri)
    model = json.loads(raw)
    required = ("model_version", "status", "data_sha256", "source_dataset_sha256",
                "data_vintage_policy", "promotion_gates", "evaluation")
    missing = [key for key in required if key not in model]
    if missing:
        raise ValueError("training_model_missing_required_fields")
    if model["data_vintage_policy"] != DATA_VINTAGE_POLICY:
        raise ValueError("unexpected_training_vintage_policy")
    contextual_policy = model.get("contextual_ts_policy")
    if not compatible_contextual_ts_policy(contextual_policy):
        raise ValueError("training_model_contextual_ts_artifact_incompatible")
    if contextual_policy.get("artifact_schema") != model.get("contextual_ts_artifact_schema"):
        raise ValueError("training_model_contextual_ts_schema_mismatch")
    if model["data_vintage_policy"] != "untouched_temporal_holdout" \
            and contextual_policy.get("status") == "promoted":
        raise ValueError("current_revision_backtest_contextual_ts_cannot_be_promoted")
    report = {
        "model_uri": model_uri, "model_sha256": hashlib.sha256(raw).hexdigest(),
        "data_sha256": model["data_sha256"],
        "source_dataset_sha256": model["source_dataset_sha256"],
        "status": model["status"], "promotion_gates": model["promotion_gates"],
        "contextual_ts": {
            "strategy_id": contextual_policy["strategy_id"],
            "strategy_version": contextual_policy["strategy_version"],
            "status": contextual_policy["status"],
            "promotion_gates": contextual_policy.get("promotion_gates", {}),
            "training_risk_uncertainty": contextual_policy.get("training_risk_uncertainty", {}),
        },
        "evaluation": model["evaluation"], "image_digest": model.get("image_digest"),
    }
    _write(output_uri, json.dumps(report, sort_keys=True, allow_nan=False).encode())
    print(json.dumps({
        "status": report["status"], "model_sha256": report["model_sha256"],
        "source_dataset_sha256": report["source_dataset_sha256"],
    }, sort_keys=True))
    return report


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    validator = subparsers.add_parser("validate")
    validator.add_argument("--input-uri", required=True)
    validator.add_argument("--output-uri", required=True)
    trainer = subparsers.add_parser("train")
    trainer.add_argument("--input-uri", required=True)
    trainer.add_argument("--output-uri", required=True)
    trainer.add_argument("--seed", type=int, default=42)
    trainer.add_argument("--episodes", type=int, default=3000)
    trainer.add_argument("--image-digest", default="local-unpinned")
    trainer.add_argument("--validation-report-uri")
    trainer.add_argument("--vertex-project")
    trainer.add_argument("--vertex-region", default="us-east1")
    trainer.add_argument("--vertex-experiment")
    trainer.add_argument("--vertex-run-name")
    verifier = subparsers.add_parser("verify")
    verifier.add_argument("--model-uri", required=True)
    verifier.add_argument("--output-uri", required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.command == "validate":
        print(json.dumps(validate(args.input_uri, args.output_uri), sort_keys=True))
    elif args.command == "train":
        train(args.input_uri, args.output_uri, seed=args.seed, episodes=args.episodes,
              image_digest=args.image_digest,
              validation_report_uri=args.validation_report_uri,
              vertex_project=args.vertex_project, vertex_region=args.vertex_region,
              vertex_experiment=args.vertex_experiment,
              vertex_run_name=args.vertex_run_name)
    else:
        verify(args.model_uri, args.output_uri)


if __name__ == "__main__":
    main()
