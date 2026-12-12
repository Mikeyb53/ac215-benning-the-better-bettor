"""Import and manage the existing local application workloads."""

from pathlib import Path

import pulumi
import pulumi_kubernetes as kubernetes
import yaml

from workloads import COMPONENTS, build_objects, validate_kubeconfig

config = pulumi.Config()
component = config.require("component")
objects = build_objects(component, config.require_object("serviceIPs"), config.get_object("imageOverrides"))
kubeconfig = Path(config.require("kubeconfigPath")).expanduser().read_text(encoding="utf-8")
validate_kubeconfig(kubeconfig)
import_existing = config.require_bool("importExisting")


def import_and_protect(obj, opts):
    if import_existing:
        opts.import_ = f"{obj['metadata']['namespace']}/{obj['metadata']['name']}"
        if "spec" in obj:
            opts.ignore_changes = ["spec"]
    if obj["kind"] == "PersistentVolumeClaim":
        opts.ignore_changes = (opts.ignore_changes or []) + [
            "metadata.annotations", "metadata.finalizers", "spec.storageClassName",
            "spec.volumeName", "spec.volumeMode",
        ]
    if obj["kind"] == "StatefulSet":
        opts.ignore_changes = (opts.ignore_changes or []) + [
            "spec.volumeClaimTemplates", "spec.podManagementPolicy",
            "spec.persistentVolumeClaimRetentionPolicy", "spec.revisionHistoryLimit",
            "spec.updateStrategy",
        ]
    if obj["kind"] in {"PersistentVolumeClaim", "StatefulSet"}:
        opts.protect = True


provider = kubernetes.Provider("kind", kubeconfig=pulumi.Output.secret(kubeconfig))
resources = kubernetes.yaml.ConfigGroup(
    "workloads", yaml=[yaml.safe_dump_all(objects)],
    transformations=[import_and_protect],
    opts=pulumi.ResourceOptions(provider=provider),
)
pulumi.export("component", component)
pulumi.export("namespace", COMPONENTS[component][1])
