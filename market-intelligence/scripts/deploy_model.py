#!/usr/bin/env python3
"""Validate a weekly-agent artifact and stage a configuration-only model release."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from market_intelligence.services.core.betting_agent import BettingAgentRepository
from market_intelligence.domain.weekly_agent import compatible_policy


def command(*args):
    return subprocess.run(
        ["gcloud", *args], check=True, stdout=subprocess.PIPE, text=True,
    ).stdout.strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="ac215-l3d-labs")
    parser.add_argument("--region", default="us-east1")
    parser.add_argument("--service", default="market-intel")
    parser.add_argument("--model-uri", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--strategy", required=True, choices=["q_learning", "linear_contextual_ts"])
    parser.add_argument("--mode", choices=["research", "approved-paper"], default="research")
    args = parser.parse_args(argv)
    if (
        not args.model_uri.startswith("gs://")
        or not args.model_uri.removeprefix("gs://").partition("/")[2]
        or any(c in args.model_uri for c in ",|\n\r#")
    ):
        parser.error("--model-uri must be a plain gs://bucket/object URI without delimiters")
    if len(args.sha256) != 64 or any(c not in "0123456789abcdef" for c in args.sha256):
        parser.error("--sha256 must be a lowercase SHA-256 digest")

    flags = ["--project", args.project]
    with tempfile.TemporaryDirectory(prefix="weekly-model-release-") as directory:
        artifact = Path(directory) / "model.json"
        command("storage", "cp", args.model_uri, str(artifact), *flags)
        if hashlib.sha256(artifact.read_bytes()).hexdigest() != args.sha256:
            parser.error("Model SHA-256 mismatch; nothing deployed")
        previous_strategy = os.environ.get("BETTING_AGENT_STRATEGY")
        try:
            os.environ["BETTING_AGENT_STRATEGY"] = args.strategy
            repository = BettingAgentRepository(None, model_path=str(artifact))
            model = repository.model()
        finally:
            if previous_strategy is None:
                os.environ.pop("BETTING_AGENT_STRATEGY", None)
            else:
                os.environ["BETTING_AGENT_STRATEGY"] = previous_strategy
        expected = "research_only" if args.mode == "research" else "promoted"
        if model.get("status") != expected:
            parser.error(
                f"Expected compatible {expected} artifact, got {model.get('status')}: "
                f"{model.get('reason')}; nothing deployed"
            )
        if args.strategy == "q_learning" and not compatible_policy(model.get("q_policy") or {}):
            parser.error("Incompatible Q-learning action schema; nothing deployed")

        # Serve a content-addressed copy, not a mutable training-output path.
        bucket = args.model_uri.removeprefix("gs://").partition("/")[0]
        release_uri = f"gs://{bucket}/weekly-risk-agent/releases/{args.sha256}/model.json"
        command(
            "storage", "cp", str(artifact), release_uri,
            "--no-clobber", "--if-generation-match=0", *flags,
        )
        released = Path(directory) / "released.json"
        command("storage", "cp", release_uri, str(released), *flags)
        if hashlib.sha256(released.read_bytes()).hexdigest() != args.sha256:
            parser.error("Existing release object SHA-256 mismatch; nothing deployed")

    revision = command(
        "run", "services", "update", args.service,
        "--region", args.region, *flags,
        "--update-env-vars",
        f"BETTING_AGENT_MODEL_PATH={release_uri},BETTING_AGENT_STRATEGY={args.strategy}",
        "--no-traffic", "--format=value(status.latestCreatedRevisionName)",
    )
    print(f"Staged revision: {revision}")
    print(f"Model: {release_uri}")
    print(f"Strategy: {args.strategy}; mode: {args.mode}. No traffic shifted.")
    print("After authenticated model-status and recommendation smoke checks, promote with:")
    print(
        f"gcloud run services update-traffic {args.service} --project {args.project} "
        f"--region {args.region} --to-revisions {revision}=100"
    )


if __name__ == "__main__":
    main()
