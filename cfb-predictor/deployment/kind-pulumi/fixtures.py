"""Render isolated fixture workloads from the existing kind manifests."""

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
NAMESPACE = re.compile(r"^[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?$")


def build_objects(component: str, namespace: str, mi_namespace: str) -> list[dict]:
    if not NAMESPACE.fullmatch(namespace) or not NAMESPACE.fullmatch(mi_namespace):
        raise ValueError("namespaces must be Kubernetes DNS labels")
    reserved = {"bettor", "mi-development", "default", "kube-system", "kube-public", "kube-node-lease"}
    if namespace in reserved or mi_namespace in reserved:
        raise ValueError("choose a namespace isolated from existing workloads")
    paths = {
        "mi": ROOT / "market-intelligence/deploy/split/kind-smoke",
        "cfb": ROOT / "cfb-predictor/deployment/kind",
    }
    if component not in paths:
        raise ValueError("component must be mi or cfb")
    if (component == "mi") != (namespace == mi_namespace):
        raise ValueError("MI must use miNamespace and CFB must use a different namespace")
    result = subprocess.run(
        ["kubectl", "kustomize", str(paths[component]), "--load-restrictor", "LoadRestrictionsNone"],
        check=True, capture_output=True, text=True,
    )
    objects = []
    for obj in yaml.safe_load_all(result.stdout):
        if not obj or obj["kind"] == "Namespace":
            continue
        obj["metadata"]["namespace"] = namespace
        if obj["kind"] == "Service":
            obj["spec"].pop("type", None)
            for port in obj["spec"].get("ports", []):
                port.pop("nodePort", None)
        if component == "mi" and obj["kind"] == "Deployment":
            container = obj["spec"]["template"]["spec"]["containers"][0]
            container["resources"]["requests"] = {"cpu": "50m", "memory": "96Mi"}
        if component == "mi" and obj["kind"] == "CronJob":
            obj["spec"]["suspend"] = True
        if component == "cfb" and obj["kind"] == "Deployment" and obj["metadata"]["name"] == "orchestrator":
            for env in obj["spec"]["template"]["spec"]["containers"][0]["env"]:
                if env["name"] in {"PLAYERINTEL_API_URL", "SUBSCRIBER_API_URL"}:
                    env["value"] = f"http://mi-gateway.{mi_namespace}.svc.cluster.local:8080"
        objects.append(obj)
    if component == "cfb":
        for name, key in [("etl-secrets", "CFBD_API_KEY"), ("orchestrator-secrets", "ANTHROPIC_API_KEY")]:
            objects.append({
                "apiVersion": "v1", "kind": "Secret",
                "metadata": {"name": name, "namespace": namespace},
                "stringData": {key: "fixture-not-a-valid-key"},
            })
    return objects


def validate_kubeconfig(kubeconfig: str) -> None:
    config = yaml.safe_load(kubeconfig)
    if config.get("current-context") != "kind-bettor-local":
        raise ValueError("the kubeconfig must explicitly target kind-bettor-local")
    contexts = {entry["name"]: entry["context"] for entry in config["contexts"]}
    clusters = {entry["name"]: entry["cluster"] for entry in config["clusters"]}
    cluster = clusters[contexts["kind-bettor-local"]["cluster"]]
    if not re.fullmatch(r"https://(?:127\.0\.0\.1|localhost):[0-9]+", cluster["server"]):
        raise ValueError("the kind API endpoint must be loopback-only")
