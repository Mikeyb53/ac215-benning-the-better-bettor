#!/usr/bin/env python3
"""Compile a small Vertex Pipeline for validating, training, and verifying a model."""

import argparse
from pathlib import Path

from kfp import compiler, dsl


def build_pipeline(image_uri: str):
    @dsl.container_component
    def validate_dataset(
        dataset_uri: str,
        report: dsl.Output[dsl.Dataset],
    ) -> dsl.ContainerSpec:
        return dsl.ContainerSpec(
            image=image_uri,
            command=["timeout", "3600", "python", "-m", "market_intelligence.services.core.weekly_training"],
            args=[
                "validate", "--input-uri", dataset_uri, "--output-uri", report.path,
            ],
        )

    @dsl.container_component
    def train_agent(
        dataset_uri: str,
        validation_report: dsl.Input[dsl.Dataset],
        model: dsl.Output[dsl.Model],
        image_digest: str,
        seed: int,
        episodes: int,
        vertex_project: str,
        vertex_region: str,
        vertex_experiment: str,
        vertex_run_name: str,
    ) -> dsl.ContainerSpec:
        return dsl.ContainerSpec(
            image=image_uri,
            command=["timeout", "3600", "python", "-m", "market_intelligence.services.core.weekly_training"],
            args=[
                "train", "--input-uri", dataset_uri, "--output-uri", model.path,
                "--validation-report-uri", validation_report.path,
                "--image-digest", image_digest, "--seed", seed,
                "--episodes", episodes, "--vertex-project", vertex_project,
                "--vertex-region", vertex_region, "--vertex-experiment", vertex_experiment,
                "--vertex-run-name", vertex_run_name,
            ],
        )

    @dsl.container_component
    def verify_agent(
        model: dsl.Input[dsl.Model],
        verification: dsl.Output[dsl.Dataset],
    ) -> dsl.ContainerSpec:
        return dsl.ContainerSpec(
            image=image_uri,
            command=["timeout", "3600", "python", "-m", "market_intelligence.services.core.weekly_training"],
            args=[
                "verify", "--model-uri", model.path, "--output-uri", verification.path,
            ],
        )

    @dsl.pipeline(
        name="weekly-risk-agent-paper-training-v1",
        description=(
            "Validate the frozen canonical dataset, train a research-only model on one "
            "CPU worker, and verify its hashes and promotion gates. Never places wagers."
        ),
    )
    def weekly_risk_agent_training(
        dataset_uri: str,
        image_digest: str,
        seed: int = 42,
        episodes: int = 3000,
        vertex_project: str = "ac215-l3d-labs",
        vertex_region: str = "us-east1",
        vertex_experiment: str = "weekly-risk-agent-paper-v1",
        vertex_run_name: str = "weekly-risk-agent-pipeline",
    ):
        validated = validate_dataset(dataset_uri=dataset_uri)
        validated.set_cpu_limit("1").set_memory_limit("4Gi")
        trained = train_agent(
            dataset_uri=dataset_uri,
            validation_report=validated.outputs["report"],
            image_digest=image_digest, seed=seed, episodes=episodes,
            vertex_project=vertex_project, vertex_region=vertex_region,
            vertex_experiment=vertex_experiment, vertex_run_name=vertex_run_name,
        )
        trained.set_cpu_limit("2").set_memory_limit("4Gi")
        verified = verify_agent(model=trained.outputs["model"])
        verified.set_cpu_limit("1").set_memory_limit("2Gi")

    return weekly_risk_agent_training


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-uri", required=True, help="Pinned Artifact Registry digest URI.")
    parser.add_argument("--output", required=True, help="Output compiled pipeline JSON path.")
    args = parser.parse_args(argv)
    if "@sha256:" not in args.image_uri:
        parser.error("--image-uri must be pinned by sha256 digest")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    compiler.Compiler().compile(
        pipeline_func=build_pipeline(args.image_uri),
        package_path=str(output),
    )
    print(f"Compiled weekly risk-agent pipeline to {output}")


if __name__ == "__main__":
    main()
