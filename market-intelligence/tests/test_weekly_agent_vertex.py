import importlib.util
import json
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import create_autospec

from google.cloud import aiplatform


def test_custom_job_sets_staging_bucket_and_preserves_bounded_worker(monkeypatch):
    path = Path(__file__).parents[1] / "scripts" / "run_weekly_agent_vertex.py"
    spec = importlib.util.spec_from_file_location("weekly_agent_vertex", path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    constructor = create_autospec(aiplatform.CustomJob)
    job = constructor.return_value
    job.state = SimpleNamespace(name="JOB_STATE_SUCCEEDED")
    job.resource_name = "projects/project/locations/us-east1/customJobs/123"
    monkeypatch.setattr(launcher.aiplatform, "CustomJob", constructor)
    monkeypatch.setattr(launcher, "_verified_model", lambda *args: {"model_sha256": "verified"})
    args = SimpleNamespace(
        bucket="authorized-bucket", prefix="weekly-risk-agent",
        image_uri="image@sha256:digest", dataset_uri="gs://authorized-bucket/dataset.json",
        seed=42, episodes=3000, project="project", region="us-east1",
        runtime_service_account="runtime@project.iam.gserviceaccount.com",
    )
    credentials = object()
    experiment = object()

    result = launcher.run_custom_job(args, credentials, experiment, "test-run")

    kwargs = constructor.call_args.kwargs
    assert kwargs["staging_bucket"] == "gs://authorized-bucket"
    assert kwargs["credentials"] is credentials
    worker = kwargs["worker_pool_specs"][0]
    assert worker["machine_spec"] == {"machine_type": "n1-standard-2"}
    assert worker["replica_count"] == 1
    assert worker["container_spec"]["image_uri"] == args.image_uri
    assert worker["container_spec"]["command"][:2] == ["timeout", "3600"]
    job.run.assert_called_once_with(
        service_account=args.runtime_service_account, experiment=experiment,
        sync=True, timeout=3600, max_wait_duration=3600,
        restart_job_on_worker_restart=False, disable_retries=True,
    )
    assert result["custom_job_state"] == "JOB_STATE_SUCCEEDED"


def test_launcher_generates_vertex_compatible_lowercase_run_ids(monkeypatch, capsys):
    path = Path(__file__).parents[1] / "scripts" / "run_weekly_agent_vertex.py"
    spec = importlib.util.spec_from_file_location("weekly_agent_vertex_ids", path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    monkeypatch.setattr(launcher, "_service_credentials", lambda _: object())
    monkeypatch.setattr(launcher.aiplatform, "init", lambda **kwargs: None)
    monkeypatch.setattr(launcher, "_ensure_experiment", lambda *args: object())
    monkeypatch.setattr(launcher, "preflight_runtime_access", lambda *args: {})
    monkeypatch.setattr(
        launcher, "run_pipeline",
        lambda args, credentials, experiment, run_id: {"run_id": run_id},
    )

    launcher.main([
        "--dataset-uri", "gs://bucket/dataset.json",
        "--image-uri", "image@sha256:digest",
        "--pipeline-spec", "pipeline.json", "--run", "pipeline",
    ])

    result = json.loads(capsys.readouterr().out)
    job_id = f"weekly-risk-agent-{result['pipeline']['run_id']}"
    assert len(job_id) < 128
    assert re.fullmatch(r"[a-z0-9-]+", job_id)


def test_pipeline_reports_success_without_nonexistent_sdk_root_property(monkeypatch):
    path = Path(__file__).parents[1] / "scripts" / "run_weekly_agent_vertex.py"
    spec = importlib.util.spec_from_file_location("weekly_agent_vertex_pipeline", path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)
    constructor = create_autospec(aiplatform.PipelineJob)
    pipeline = constructor.return_value
    pipeline.state = SimpleNamespace(name="PIPELINE_STATE_SUCCEEDED")
    pipeline.resource_name = "projects/project/locations/us-east1/pipelineJobs/test"
    monkeypatch.setattr(launcher.aiplatform, "PipelineJob", constructor)
    monkeypatch.setattr(launcher.storage, "Client", lambda **kwargs: SimpleNamespace(bucket=lambda _: object()))
    monkeypatch.setattr(launcher, "_upload_immutable", lambda *args: "gs://bucket/template.json")
    monkeypatch.setattr(launcher.Path, "is_file", lambda _: True)
    monkeypatch.setattr(launcher.Path, "read_bytes", lambda _: b"{}")
    args = SimpleNamespace(
        bucket="bucket", prefix="weekly-risk-agent", pipeline_spec="pipeline.json",
        project="project", region="us-east1", dataset_uri="gs://bucket/data",
        image_uri="image@sha256:digest", seed=42, episodes=3000,
        runtime_service_account="runtime@project.iam.gserviceaccount.com",
    )

    result = launcher.run_pipeline(args, object(), object(), "test-run")

    assert result["pipeline_state"] == "PIPELINE_STATE_SUCCEEDED"
    assert result["pipeline_root"] == constructor.call_args.kwargs["pipeline_root"]
    assert result["pipeline_root"] == "gs://bucket/weekly-risk-agent/pipeline-runs/test-run"
