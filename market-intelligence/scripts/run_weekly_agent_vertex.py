#!/usr/bin/env python3
"""Run the bounded weekly agent CustomJob and/or Vertex Pipeline."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid

from google.cloud import aiplatform, storage
from google.auth import impersonated_credentials
from google.oauth2 import service_account

EXPERIMENT = "weekly-risk-agent-paper-v1"


def _service_credentials(credentials_file: str | None):
    path = credentials_file or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if not path:
        raise ValueError("supply --credentials-file or GOOGLE_APPLICATION_CREDENTIALS")
    return service_account.Credentials.from_service_account_file(
        path, scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )


def _ensure_experiment(project: str, region: str):
    experiment = aiplatform.Experiment.get(
        experiment_name=EXPERIMENT, project=project, location=region,
    )
    if experiment is None:
        experiment = aiplatform.Experiment.create(
            experiment_name=EXPERIMENT,
            description="Research-only weekly paper betting model evaluation.",
            project=project, location=region,
        )
    return experiment


def _upload_immutable(bucket, object_name: str, content: bytes, content_type: str) -> str:
    digest = hashlib.sha256(content).hexdigest()
    blob = bucket.blob(object_name)
    if blob.exists():
        blob.reload()
        if blob.metadata and blob.metadata.get("sha256") == digest:
            return f"gs://{bucket.name}/{object_name}"
        raise ValueError("immutable_gcs_object_already_exists_with_different_content")
    blob.metadata = {"sha256": digest}
    blob.upload_from_string(
        content, content_type=content_type, if_generation_match=0,
    )
    return f"gs://{bucket.name}/{object_name}"


def _verified_model(uri: str, credentials, project: str) -> dict:
    bucket_name, _, object_name = uri.removeprefix("gs://").partition("/")
    raw = storage.Client(project=project, credentials=credentials).bucket(
        bucket_name,
    ).blob(object_name).download_as_bytes()
    model = json.loads(raw)
    if not model.get("model_version") or not model.get("source_dataset_sha256"):
        raise ValueError("custom_job_model_artifact_missing_lineage")
    return {
        "model_uri": uri,
        "model_sha256": hashlib.sha256(raw).hexdigest(),
        "source_dataset_sha256": model["source_dataset_sha256"],
        "model_status": model.get("status", "blocked"),
        "promotion_gates": model.get("promotion_gates", {}),
        "data_vintage_policy": model.get("data_vintage_policy"),
    }


def preflight_runtime_access(args, source_credentials) -> dict:
    runtime_credentials = impersonated_credentials.Credentials(
        source_credentials=source_credentials,
        target_principal=args.runtime_service_account,
        target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
        lifetime=600,
    )
    client = storage.Client(project=args.project, credentials=runtime_credentials)
    bucket = client.bucket(args.bucket)
    bucket_name, _, object_name = args.dataset_uri.removeprefix("gs://").partition("/")
    if bucket_name != args.bucket or not object_name:
        raise ValueError("dataset_must_be_in_the_authorized_artifact_bucket")
    dataset_blob = bucket.blob(object_name)
    dataset_blob.reload()
    raw_dataset = dataset_blob.download_as_bytes()
    dataset_hash = hashlib.sha256(raw_dataset).hexdigest()
    if not dataset_blob.metadata or dataset_blob.metadata.get("sha256") != dataset_hash:
        raise ValueError("runtime_dataset_hash_or_object_metadata_mismatch")
    dataset = json.loads(raw_dataset)
    if dataset.get("schema_version") != "weekly-risk-data-v1":
        raise ValueError("runtime_dataset_schema_mismatch")
    if dataset.get("data_vintage_policy") != "current_revision_backtest":
        raise ValueError("runtime_dataset_vintage_policy_mismatch")

    check_object = bucket.blob(
        f"{args.prefix.rstrip('/')}/preflight/runtime-{uuid.uuid4().hex}.json",
    )
    check_object.upload_from_string(b"paper-agent-runtime-access-check", if_generation_match=0)
    check_generation = check_object.generation
    check_object.delete(if_generation_match=check_generation)

    aiplatform.init(
        project=args.project, location=args.region, credentials=runtime_credentials,
        experiment=EXPERIMENT,
    )
    run_name = f"access-check-{uuid.uuid4().hex[:12]}"
    aiplatform.start_run(run=run_name)
    try:
        aiplatform.log_params({
            "purpose": "preflight-only; no training or wagers",
            "dataset_sha256": dataset_hash,
        })
        aiplatform.log_metrics({"preflight/runtime_identity_access": 1.0})
    finally:
        aiplatform.end_run()
    aiplatform.init(
        project=args.project, location=args.region, credentials=source_credentials,
        experiment=EXPERIMENT,
    )
    return {
        "runtime_service_account": args.runtime_service_account,
        "dataset_sha256_verified": dataset_hash,
        "dataset_schema": dataset["schema_version"],
        "runtime_bucket_read_write_delete": "verified; own preflight object removed",
        "runtime_vertex_experiment_run": run_name,
    }


def run_custom_job(args, credentials, experiment, run_id: str) -> dict:
    output_uri = (
        f"gs://{args.bucket}/{args.prefix.rstrip('/')}/models/custom-jobs/"
        f"{run_id}/model.json"
    )
    worker_pool_specs = [{
        "machine_spec": {"machine_type": "n1-standard-2"},
        "replica_count": 1,
        "container_spec": {
            "image_uri": args.image_uri,
            "command": ["timeout", "3600", "python", "-m",
                        "market_intelligence.services.core.weekly_training"],
            "args": [
                "train", "--input-uri", args.dataset_uri,
                "--output-uri", output_uri, "--seed", str(args.seed),
                "--episodes", str(args.episodes), "--image-digest", args.image_uri,
                "--vertex-project", args.project, "--vertex-region", args.region,
                "--vertex-experiment", EXPERIMENT,
                "--vertex-run-name", f"custom-{run_id}",
            ],
            "env": [
                {"name": "PYTHONDONTWRITEBYTECODE", "value": "1"},
                {"name": "OPENBLAS_NUM_THREADS", "value": "1"},
                {"name": "OMP_NUM_THREADS", "value": "1"},
                {"name": "MKL_NUM_THREADS", "value": "1"},
            ],
        },
    }]
    job = aiplatform.CustomJob(
        display_name=f"weekly-risk-agent-{run_id}",
        worker_pool_specs=worker_pool_specs,
        base_output_dir=(
            f"gs://{args.bucket}/{args.prefix.rstrip('/')}/vertex-output/custom-jobs/{run_id}"
        ),
        staging_bucket=f"gs://{args.bucket}",
        credentials=credentials,
        project=args.project, location=args.region, labels={
            "workflow": "weekly-risk-agent", "purpose": "paper-training",
        },
    )
    job.run(
        service_account=args.runtime_service_account,
        experiment=experiment, sync=True, timeout=3600,
        max_wait_duration=3600, restart_job_on_worker_restart=False,
        disable_retries=True,
    )
    state = str(getattr(job.state, "name", job.state))
    if "SUCCEEDED" not in state and "COMPLETED" not in state:
        raise RuntimeError(f"weekly_agent_custom_job_not_succeeded:{state}")
    model = _verified_model(output_uri, credentials, args.project)
    return {
        "custom_job_resource": job.resource_name,
        "custom_job_state": state,
        "custom_job_model": model,
    }


def run_pipeline(args, credentials, experiment, run_id: str) -> dict:
    pipeline_spec = Path(args.pipeline_spec)
    if not pipeline_spec.is_file():
        raise ValueError("compiled_pipeline_spec_not_found")
    spec_bytes = pipeline_spec.read_bytes()
    spec_hash = hashlib.sha256(spec_bytes).hexdigest()
    bucket = storage.Client(
        project=args.project, credentials=credentials,
    ).bucket(args.bucket)
    template_uri = _upload_immutable(
        bucket, f"{args.prefix.rstrip('/')}/pipelines/{spec_hash}.json",
        spec_bytes, "application/json",
    )
    pipeline_root = (
        f"gs://{args.bucket}/{args.prefix.rstrip('/')}/pipeline-runs/{run_id}"
    )
    pipeline = aiplatform.PipelineJob(
        display_name=f"weekly-risk-agent-pipeline-{run_id}",
        template_path=template_uri,
        job_id=f"weekly-risk-agent-{run_id}",
        pipeline_root=pipeline_root,
        parameter_values={
            "dataset_uri": args.dataset_uri,
            "image_digest": args.image_uri,
            "seed": args.seed,
            "episodes": args.episodes,
            "vertex_project": args.project,
            "vertex_region": args.region,
            "vertex_experiment": EXPERIMENT,
            "vertex_run_name": f"pipeline-{run_id}",
        },
        enable_caching=False,
        labels={"workflow": "weekly-risk-agent", "purpose": "paper-training"},
        project=args.project, location=args.region,
    )
    pipeline.submit(
        service_account=args.runtime_service_account, experiment=experiment,
    )
    pipeline.wait()
    state = str(getattr(pipeline.state, "name", pipeline.state))
    if "SUCCEEDED" not in state and "COMPLETED" not in state:
        raise RuntimeError(f"weekly_agent_pipeline_not_succeeded:{state}")
    return {
        "pipeline_resource": pipeline.resource_name,
        "pipeline_state": state,
        "pipeline_spec_sha256": spec_hash,
        "pipeline_template_uri": template_uri,
        "pipeline_root": pipeline_root,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="ac215-l3d-labs")
    parser.add_argument("--region", default="us-east1")
    parser.add_argument("--bucket", default="mega-pipeline-l3d-bucket")
    parser.add_argument("--prefix", default="weekly-risk-agent")
    parser.add_argument(
        "--runtime-service-account",
        default="market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com",
    )
    parser.add_argument("--credentials-file")
    parser.add_argument("--dataset-uri", required=True)
    parser.add_argument("--image-uri", required=True)
    parser.add_argument("--pipeline-spec", required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--episodes", type=int, default=3000)
    parser.add_argument("--run", choices=("custom-job", "pipeline", "both"), default="both")
    args = parser.parse_args(argv)
    if "@sha256:" not in args.image_uri:
        parser.error("--image-uri must be pinned by sha256 digest")
    if not args.dataset_uri.startswith("gs://"):
        parser.error("--dataset-uri must be an immutable GCS object")
    if args.episodes < 1 or args.episodes > 5000:
        parser.error("--episodes must be between 1 and 5000")

    credentials = _service_credentials(args.credentials_file)
    aiplatform.init(project=args.project, location=args.region, credentials=credentials)
    experiment = _ensure_experiment(args.project, args.region)
    runtime_preflight = preflight_runtime_access(args, credentials)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dt%H%M%Sz") + "-" + uuid.uuid4().hex[:8]
    results = {
        "project": args.project, "region": args.region,
        "dataset_uri": args.dataset_uri, "image_uri": args.image_uri,
        "experiment": EXPERIMENT, "run_id": run_id,
        "runtime_preflight": runtime_preflight,
        "seed": args.seed, "episodes": args.episodes,
    }
    if args.run in {"custom-job", "both"}:
        results["custom_job"] = run_custom_job(
            args, credentials, experiment, f"{run_id}-custom",
        )
    if args.run in {"pipeline", "both"}:
        results["pipeline"] = run_pipeline(
            args, credentials, experiment, f"{run_id}-pipeline",
        )
    print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
