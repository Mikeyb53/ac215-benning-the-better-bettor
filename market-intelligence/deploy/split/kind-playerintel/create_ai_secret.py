"""Configure the approved local development PlayerIntel AI resources."""

import json
import os
import subprocess
import tempfile
from pathlib import Path


CORPUS = "projects/473303516748/locations/us-west1/ragCorpora/4611686018427387904"
BUCKET = "ac215-l3d-labs-playerintel-rag-dev"


def main():
    if not os.environ.get("KUBECONFIG"):
        raise RuntimeError("Set KUBECONFIG to the isolated bettor-local kubeconfig")
    service = json.loads(subprocess.check_output([
        "gcloud", "run", "services", "describe", "market-intel",
        "--project", "ac215-l3d-labs", "--region", "us-east1", "--format=json",
    ]))
    environment = {
        entry["name"]: entry.get("value", "")
        for entry in service["spec"]["template"]["spec"]["containers"][0].get("env", [])
    }
    analyst_corpus = environment.get("RAG_CORPUS_RESOURCE_NAME", "")
    model = environment.get("GEMINI_MODEL", "")
    if not model or not analyst_corpus or analyst_corpus.split("/")[-1] == CORPUS.split("/")[-1]:
        raise RuntimeError("A model and a separate analyst corpus must be configured")
    values = {
        "GEMINI_MODEL": model,
        "RAG_CORPUS_RESOURCE_NAME": analyst_corpus,
        "PLAYERINTEL_RAG_CORPUS": CORPUS,
        "PLAYERINTEL_RAG_BUCKET": BUCKET,
        "PLAYERINTEL_FRONTEND_URL": "http://localhost:3000/playerintel",
    }
    kubectl = ["kubectl", "--context", "kind-bettor-local", "-n", "mi-development"]
    with tempfile.TemporaryDirectory(prefix="bettor-playerintel-") as directory:
        files = []
        for key, value in values.items():
            path = Path(directory) / key
            path.write_text(value, encoding="utf-8")
            files.append(f"--from-file={key}={path}")
        manifest = subprocess.check_output([
            *kubectl, "create", "secret", "generic", "mi-playerintel-ai",
            *files, "--dry-run=client", "-o", "json",
        ])
        subprocess.run(
            [*kubectl, "apply", "--server-side", "-f", "-"], input=manifest, check=True
        )


if __name__ == "__main__":
    main()
