"""Deploy fixture-only workloads using separate local Pulumi stacks."""

from pathlib import Path

import pulumi
import pulumi_kubernetes as k8s
import yaml

from fixtures import build_objects, validate_kubeconfig

config = pulumi.Config()
component = config.require("component")
namespace_name = config.require("namespace")
mi_namespace = config.require("miNamespace")
kubeconfig = Path(config.require("kubeconfigPath")).expanduser().read_text(encoding="utf-8")
validate_kubeconfig(kubeconfig)
objects = build_objects(component, namespace_name, mi_namespace)
provider = k8s.Provider("kind", kubeconfig=pulumi.Output.secret(kubeconfig))
namespace = k8s.core.v1.Namespace(
    "fixture-namespace",
    metadata={"name": namespace_name},
    opts=pulumi.ResourceOptions(provider=provider, protect=True),
)
workloads = k8s.yaml.ConfigGroup(
    "fixture-workloads",
    yaml=[yaml.safe_dump_all(objects)],
    opts=pulumi.ResourceOptions(provider=provider, depends_on=[namespace]),
)
pulumi.export("namespace", namespace_name)
pulumi.export("component", component)
