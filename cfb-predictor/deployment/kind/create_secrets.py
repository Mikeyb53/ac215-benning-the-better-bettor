"""Create local kind secrets using Docker Compose's resolved environment."""

import json
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
CONTEXT = "kind-bettor-local"
SECRETS = (
    ("etl-worker", "CFBD_API_KEY", "etl-secrets"),
    ("orchestrator", "ANTHROPIC_API_KEY", "orchestrator-secrets"),
)


def main():
    config = json.loads(
        subprocess.check_output(
            ["docker", "compose", "config", "--format", "json"], cwd=ROOT, text=True
        )
    )
    values = []
    for service, key, secret in SECRETS:
        value = config["services"][service]["environment"].get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(f"{key} must be set for {service} in the Compose configuration")
        values.append((key, secret, value))

    with tempfile.TemporaryDirectory(prefix="bettor-kind-secrets-") as directory:
        for key, secret, value in values:
            path = Path(directory) / key
            path.write_text(value, encoding="utf-8")
            manifest = subprocess.check_output(
                [
                    "kubectl", "--context", CONTEXT, "-n", "bettor",
                    "create", "secret", "generic", secret,
                    f"--from-file={key}={path}", "--dry-run=client", "-o", "json",
                ]
            )
            subprocess.run(
                [
                    "kubectl", "--context", CONTEXT, "-n", "bettor", "apply",
                    "--server-side", "--force-conflicts", "-f", "-",
                ],
                input=manifest,
                check=True,
            )


if __name__ == "__main__":
    main()
