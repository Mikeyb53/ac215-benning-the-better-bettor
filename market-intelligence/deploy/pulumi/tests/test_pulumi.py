"""Exercise the actual Pulumi entry point using only Pulumi mocks."""

import json
import runpy
import unittest
from pathlib import Path

import pulumi
import yaml

from stack import WORKLOAD_ACCOUNTS

RESOURCES = {}
PROVIDERS = {}


class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args):
        RESOURCES[(args.typ, args.name)] = args.inputs
        PROVIDERS[(args.typ, args.name)] = args.provider
        return [f"{args.name}_id", args.inputs]

    def call(self, args):
        if args.token == "kubernetes:yaml:decode":
            return {"result": list(yaml.safe_load_all(args.args["text"]))}
        return {}


pulumi.runtime.set_mocks(Mocks(), project="market-intelligence-gke", stack="test", preview=False)
pulumi.runtime.set_all_config({
    "market-intelligence-gke:namespace": "mi-test",
    "market-intelligence-gke:apiImage": "example/mi@sha256:" + "a" * 64,
    "market-intelligence-gke:gatewayImage": "example/gateway@sha256:" + "b" * 64,
    "market-intelligence-gke:kubeconfig": "mock-kubeconfig",
    "market-intelligence-gke:serviceAccounts": json.dumps({
        name: f"{name}@example.iam.gserviceaccount.com" for name in WORKLOAD_ACCOUNTS
    }),
})
PROGRAM = runpy.run_path(str(Path(__file__).resolve().parents[1] / "__main__.py"))


class PulumiTest(unittest.TestCase):
    @pulumi.runtime.test
    def test_resources_are_registered_with_explicit_provider(self):
        group = PROGRAM["resources"]
        def verify(_):
            provider = RESOURCES[("pulumi:providers:kubernetes", "mi-cluster")]
            self.assertIn("kubeconfig", provider)
            services = [inputs for (kind, _), inputs in RESOURCES.items()
                        if kind == "kubernetes:core/v1:Service"]
            self.assertEqual(len(services), 6)
            self.assertTrue(all(service["metadata"]["namespace"] == "mi-test" for service in services))
            self.assertEqual(
                len([1 for kind, _ in RESOURCES if kind == "kubernetes:apps/v1:Deployment"]), 6
            )
            cron = next(inputs for (kind, _), inputs in RESOURCES.items()
                        if kind == "kubernetes:batch/v1:CronJob")
            self.assertTrue(cron["spec"]["suspend"])
            self.assertFalse(any(kind.startswith("gcp:") for kind, _ in RESOURCES))
            workload_providers = [provider for (kind, _), provider in PROVIDERS.items()
                                  if kind.startswith(("kubernetes:core/", "kubernetes:apps/", "kubernetes:batch/"))]
            self.assertEqual(len(workload_providers), 21)
            self.assertTrue(all(provider and "mi-cluster" in provider for provider in workload_providers))

        return group.resources.apply(lambda resources: pulumi.Output.all(*(resource.id for resource in resources.values()))).apply(verify)
