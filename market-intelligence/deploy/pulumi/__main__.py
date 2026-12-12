"""Deploy MI workloads to an existing, explicitly configured Kubernetes cluster."""

import pulumi
import pulumi_kubernetes as kubernetes
import yaml

from stack import build_objects

config = pulumi.Config()
namespace = config.require("namespace")
objects = build_objects(
    namespace,
    config.require("apiImage"),
    config.require("gatewayImage"),
    config.require_object("serviceAccounts"),
)
provider = kubernetes.Provider("mi-cluster", kubeconfig=config.require_secret("kubeconfig"))
resources = kubernetes.yaml.ConfigGroup(
    "mi-workloads",
    yaml=[yaml.safe_dump_all(objects)],
    opts=pulumi.ResourceOptions(provider=provider),
)
pulumi.export("namespace", namespace)
pulumi.export("gatewayService", f"mi-gateway.{namespace}.svc.cluster.local:8080")
