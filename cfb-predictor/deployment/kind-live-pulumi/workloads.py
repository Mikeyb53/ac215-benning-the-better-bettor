"""Render the existing kind configurations without reading secret values."""

import re
import subprocess
from ipaddress import ip_address
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
COMPONENTS = {
    "cfb": (ROOT / "cfb-predictor/deployment/kind", "bettor"),
    "mi": (ROOT / "market-intelligence/deploy/split/kind-playerintel-scheduled", "mi-development"),
}


def build_objects(component: str, service_ips: dict[str, str], image_overrides: dict[str, str] | None = None) -> list[dict]:
    if component not in COMPONENTS:
        raise ValueError("component must be cfb or mi")
    path, namespace = COMPONENTS[component]
    if image_overrides is None:
        image_overrides = {}
    if not isinstance(image_overrides, dict) or any(
        not isinstance(image, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9_][a-zA-Z0-9_.-]*", image)
        for image in image_overrides.values()
    ):
        raise ValueError("imageOverrides must map Deployment names to tagged local images")
    rendered = subprocess.run(
        ["kubectl", "kustomize", str(path), "--load-restrictor", "LoadRestrictionsNone"],
        check=True, capture_output=True, text=True,
    )
    objects = []
    for obj in yaml.safe_load_all(rendered.stdout):
        if not obj or obj["kind"] == "Namespace":
            continue
        if obj["kind"] == "Secret" or obj["metadata"].get("namespace") != namespace:
            raise ValueError("unexpected Secret or resource namespace")
        if obj["kind"] == "Service":
            name = obj["metadata"]["name"]
            address = service_ips.get(name)
            if not isinstance(address, str):
                raise ValueError(f"missing allocated cluster IP for {name}")
            ip_address(address)
            obj["spec"]["clusterIP"] = address
            obj["spec"]["clusterIPs"] = [address]
        if obj["kind"] == "Deployment" and obj["metadata"]["name"] in image_overrides:
            obj["spec"]["template"]["spec"]["containers"][0]["image"] = image_overrides[obj["metadata"]["name"]]
        objects.append(obj)
    if not objects:
        raise ValueError("no workload resources rendered")
    if set(service_ips) != {obj["metadata"]["name"] for obj in objects if obj["kind"] == "Service"}:
        raise ValueError("serviceIPs must contain exactly the component's Services")
    if set(image_overrides) - {obj["metadata"]["name"] for obj in objects if obj["kind"] == "Deployment"}:
        raise ValueError("imageOverrides contains an unknown Deployment")
    return objects


def validate_kubeconfig(kubeconfig: str) -> None:
    config = yaml.safe_load(kubeconfig)
    if config.get("current-context") != "kind-bettor-local":
        raise ValueError("kubeconfig must target kind-bettor-local")
    contexts = {entry["name"]: entry["context"] for entry in config["contexts"]}
    clusters = {entry["name"]: entry["cluster"] for entry in config["clusters"]}
    server = clusters[contexts["kind-bettor-local"]["cluster"]]["server"]
    if not re.fullmatch(r"https://(?:127\.0\.0\.1|localhost):[0-9]+", server):
        raise ValueError("kind API server must be loopback-only")
