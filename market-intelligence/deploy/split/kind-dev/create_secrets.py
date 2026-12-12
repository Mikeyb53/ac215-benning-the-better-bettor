"""Prepare local kind secrets for read-only development subscriber testing."""

import json
import os
import subprocess
import tempfile
from pathlib import Path


CONTEXT = "kind-bettor-local"
NAMESPACE = "mi-development"
INSTANCE = "ac215-l3d-labs:us-east1:l3d-labs-database-dev"
IAM_USER = "market-intel-runtime-648@ac215-l3d-labs.iam"


def main():
    if not os.environ.get("KUBECONFIG"):
        raise RuntimeError("Set KUBECONFIG to the isolated bettor-local kubeconfig")

    adc = Path.home() / ".config/gcloud/application_default_credentials.json"
    credentials = json.loads(adc.read_text(encoding="utf-8"))
    impersonation_url = credentials.get("service_account_impersonation_url", "")
    expected_account = IAM_USER + ".gserviceaccount.com"
    if credentials.get("type") != "impersonated_service_account" or (
        f"/serviceAccounts/{expected_account}:generateAccessToken" not in impersonation_url
    ):
        raise RuntimeError("ADC must impersonate the development Cloud SQL runtime account")

    service = json.loads(subprocess.check_output([
        "gcloud", "run", "services", "describe", "market-intel",
        "--project", "ac215-l3d-labs", "--region", "us-east1", "--format=json",
    ]))
    environment = {
        entry["name"]: entry.get("value", "")
        for entry in service["spec"]["template"]["spec"]["containers"][0].get("env", [])
    }
    client = environment.get("OAUTH_CLIENT_ID", "")
    if not client.endswith(".apps.googleusercontent.com"):
        raise RuntimeError("The existing Cloud Run service has no usable OAuth client ID")
    values = {
        "OAUTH_CLIENT_ID": client,
        "CLOUD_SQL_INSTANCE": INSTANCE,
        "DATABASE_NAME": "bettor_db",
        "DATABASE_USER": IAM_USER,
        "GOOGLE_CLOUD_PROJECT": "ac215-l3d-labs",
        "GOOGLE_CLOUD_REGION": "us-east1",
    }
    kubectl = ["kubectl", "--context", CONTEXT, "-n", NAMESPACE]
    with tempfile.TemporaryDirectory(prefix="bettor-dev-config-") as directory:
        files = []
        for key, value in values.items():
            path = Path(directory) / key
            path.write_text(value, encoding="utf-8")
            files.append(f"--from-file={key}={path}")
        secrets = (
            ("mi-dev-database-auth", files),
            ("mi-dev-adc", [f"--from-file=adc.json={adc}"]),
        )
        for name, sources in secrets:
            manifest = subprocess.check_output([
                *kubectl, "create", "secret", "generic", name, *sources,
                "--dry-run=client", "-o", "json",
            ])
            subprocess.run(
                [*kubectl, "apply", "--server-side", "-f", "-"],
                input=manifest,
                check=True,
            )


if __name__ == "__main__":
    main()
