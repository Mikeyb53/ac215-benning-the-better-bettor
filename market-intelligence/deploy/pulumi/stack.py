"""Prepare the existing MI Kubernetes resources for a separate Pulumi stack."""

import re
from pathlib import Path

import yaml

SPLIT_DIR = Path(__file__).resolve().parents[1] / "split"
MANIFESTS = ("workloads.yaml", "gateway.yaml", "playerintel.yaml")
WORKLOAD_ACCOUNTS = frozenset({
    "mi-core", "mi-gametime", "mi-gameplan", "mi-gamehut",
    "mi-playerintel", "mi-playerintel-ingest",
})
IMAGE_PATTERN = re.compile(r"^[^\s@]+@sha256:[0-9a-f]{64}$")
NAMESPACE_PATTERN = re.compile(r"^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$")


def build_objects(namespace: str, api_image: str, gateway_image: str, identities: dict[str, str]) -> list[dict]:
    """Render the checked-in base manifests without local fixture overrides."""
    if not NAMESPACE_PATTERN.fullmatch(namespace):
        raise ValueError("namespace must be a Kubernetes DNS label")
    if not IMAGE_PATTERN.fullmatch(api_image) or not IMAGE_PATTERN.fullmatch(gateway_image):
        raise ValueError("apiImage and gatewayImage must be pinned by sha256 digest")
    if not isinstance(identities, dict) or set(identities) != WORKLOAD_ACCOUNTS:
        raise ValueError("serviceAccounts must map all six workload service accounts")
    if any(not isinstance(value, str) or not value.endswith(".iam.gserviceaccount.com")
           for value in identities.values()):
        raise ValueError("serviceAccounts values must be Google service account email addresses")

    objects = []
    for filename in MANIFESTS:
        with (SPLIT_DIR / "kubernetes" / filename).open(encoding="utf-8") as source:
            objects.extend(obj for obj in yaml.safe_load_all(source) if obj)
    objects.append({
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "mi-gateway-config"},
        "data": {"nginx.conf": (SPLIT_DIR / "gateway" / "nginx.conf").read_text(encoding="utf-8")},
    })
    for obj in objects:
        metadata = obj["metadata"]
        metadata["namespace"] = namespace
        name = metadata["name"]
        if obj["kind"] == "ServiceAccount" and name in identities:
            metadata.setdefault("annotations", {})["iam.gke.io/gcp-service-account"] = identities[name]
        if obj["kind"] == "Deployment":
            container = obj["spec"]["template"]["spec"]["containers"][0]
            container["image"] = gateway_image if name == "mi-gateway" else api_image
        if obj["kind"] == "CronJob":
            obj["spec"]["suspend"] = True
            obj["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["image"] = api_image
    return objects
