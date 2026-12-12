import hashlib
import json
from datetime import datetime, timezone
from unittest.mock import create_autospec

import pytest

from market_intelligence.services.core import weekly_training as weekly_training


UTC = timezone.utc


def _dataset():
    return {
        "schema_version": weekly_training.SCHEMA_VERSION,
        "as_of": datetime(2026, 12, 1, tzinfo=UTC).isoformat(),
        "games": [{
            "game_id": "game-1", "canonical_contest_id": "contest-1",
            "commence_time": datetime(2025, 9, 1, tzinfo=UTC).isoformat(),
            "home_team": "A", "away_team": "B", "home_score": 21, "away_score": 14,
            "completed": True, "mapping_status": "exact",
        }],
        "quotes": [],
    }


def test_read_dataset_parses_times_and_hashes_frozen_bytes(monkeypatch):
    raw = json.dumps(_dataset(), sort_keys=True).encode()
    monkeypatch.setattr(weekly_training, "_read", lambda _: raw)

    data, digest = weekly_training.read_dataset("gs://bucket/dataset.json")

    assert data["games"][0]["commence_time"].tzinfo == UTC
    assert digest == hashlib.sha256(raw).hexdigest()


def test_training_preserves_blocked_status_and_dataset_lineage(monkeypatch):
    raw = json.dumps(_dataset(), sort_keys=True).encode()
    written = {}
    monkeypatch.setattr(weekly_training, "_read", lambda _: raw)
    monkeypatch.setattr(weekly_training, "_write", lambda _uri, body: written.update(uri=_uri, body=body))

    result = weekly_training.train("dataset.json", "model.json", seed=17, episodes=2)
    saved = json.loads(written["body"])

    assert result["status"] == saved["status"] == "blocked"
    assert result["source_dataset_sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["data_sha256"] == hashlib.sha256(raw).hexdigest()
    assert saved["data_vintage_policy"] == "current_revision_backtest"
    assert saved["training_seed"] == 17
    assert saved["promotion_gates"] == {}


def test_training_rejects_changed_dataset_after_validation(monkeypatch):
    raw = json.dumps(_dataset(), sort_keys=True).encode()
    validation = json.dumps({"source_dataset_sha256": "not-the-dataset"}).encode()
    monkeypatch.setattr(
        weekly_training, "_read",
        lambda uri: raw if uri == "dataset.json" else validation,
    )

    with pytest.raises(ValueError, match="validated_dataset_changed_before_training"):
        weekly_training.train(
            "dataset.json", "model.json", validation_report_uri="validation.json",
        )


def test_vertex_tracking_requires_project_and_experiment_together(monkeypatch):
    raw = json.dumps(_dataset(), sort_keys=True).encode()
    monkeypatch.setattr(weekly_training, "_read", lambda _: raw)

    with pytest.raises(ValueError, match="vertex_project_and_experiment_must_be_set_together"):
        weekly_training.train(
            "dataset.json", "model.json", vertex_project="ac215-l3d-labs",
        )


def test_vertex_tracking_uses_installed_sdk_run_signature(monkeypatch):
    from google.cloud import aiplatform

    start_run = create_autospec(aiplatform.start_run)
    initialize = create_autospec(aiplatform.init)
    monkeypatch.setattr(aiplatform, "start_run", start_run)
    monkeypatch.setattr(aiplatform, "init", initialize)
    monkeypatch.setattr(aiplatform.Experiment, "get", lambda **kwargs: object())
    monkeypatch.setattr(aiplatform, "log_params", lambda params: None)
    monkeypatch.setattr(aiplatform, "log_metrics", lambda metrics: None)
    monkeypatch.setattr(aiplatform, "end_run", lambda: None)

    weekly_training._track_vertex(
        {}, project="project", region="us-east1", experiment="experiment",
        run_name="training-run", dataset_uri="gs://bucket/data", image_digest="sha256",
        seed=42, episodes=3000,
    )
    start_run.assert_called_once_with(run="training-run")
    initialize.assert_called_with(
        project="project", location="us-east1", experiment="experiment",
    )


def test_verify_reports_the_blocked_model_without_promoting_it(monkeypatch):
    contextual_policy = weekly_training.build_training_result(
        [], [], seed=17, episodes=1,
    )["contextual_ts_policy"]
    artifact = {
        "model_version": "test", "status": "blocked",
        "data_sha256": "a" * 64, "source_dataset_sha256": "b" * 64,
        "data_vintage_policy": "current_revision_backtest",
        "promotion_gates": {}, "evaluation": {"weeks": 0, "strategies": {}},
        "contextual_ts_policy": contextual_policy,
        "contextual_ts_artifact_schema": contextual_policy["artifact_schema"],
    }
    raw = json.dumps(artifact, sort_keys=True).encode()
    written = {}
    monkeypatch.setattr(weekly_training, "_read", lambda _: raw)
    monkeypatch.setattr(weekly_training, "_write", lambda _uri, body: written.update(body=body))

    report = weekly_training.verify("model.json", "verification.json")

    assert report["status"] == "blocked"
    assert hashlib.sha256(raw).hexdigest() == report["model_sha256"]
    assert json.loads(written["body"])["status"] == "blocked"


def test_read_dataset_rejects_unknown_schema(monkeypatch):
    monkeypatch.setattr(weekly_training, "_read", lambda _: b'{"schema_version":"other"}')

    with pytest.raises(ValueError, match="unsupported_weekly_training_dataset_schema"):
        weekly_training.read_dataset("dataset.json")


def test_vertex_metric_names_cover_contextual_selector_risk_and_promotion_gates():
    policy = weekly_training.build_training_result([], [], seed=17, episodes=1)[
        "contextual_ts_policy"
    ]
    policy["promotion_gates"] = {
        "untouched_temporal_test_data_available": False,
        "observed_weekly_cvar_within_budget": True,
    }
    result = {
        "contextual_ts_policy": policy,
        "evaluation": {
            "strategies": {
                "linear_contextual_ts": {
                    "net_profit": -2.0, "observed_weekly_cvar95_loss": 4.0,
                    "modeled_weekly_cvar95_loss": 3.0, "stake_units": 5,
                    "week_block_uncertainty": {"lower_95": -1.0},
                },
            },
        },
    }

    metrics = weekly_training._flatten_metrics(result)

    assert metrics["heldout/linear_contextual_ts/net_profit"] == -2.0
    assert metrics["heldout/linear_contextual_ts/observed_weekly_cvar95_loss"] == 4.0
    assert metrics["heldout/linear_contextual_ts/modeled_weekly_cvar95_loss"] == 3.0
    assert metrics["promotion/linear_contextual_ts/untouched_temporal_test_data_available"] == 0.0
    assert metrics["promotion/linear_contextual_ts/observed_weekly_cvar_within_budget"] == 1.0
