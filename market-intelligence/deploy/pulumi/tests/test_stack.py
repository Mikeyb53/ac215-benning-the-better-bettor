"""Verify the workload contract without contacting a Kubernetes cluster."""

import unittest

from stack import WORKLOAD_ACCOUNTS, build_objects

API_IMAGE = "registry.example/mi@sha256:" + "a" * 64
GATEWAY_IMAGE = "registry.example/gateway@sha256:" + "b" * 64
IDENTITIES = {name: f"{name}@example.iam.gserviceaccount.com" for name in WORKLOAD_ACCOUNTS}


class StackTest(unittest.TestCase):
    def setUp(self):
        self.objects = build_objects("mi-test", API_IMAGE, GATEWAY_IMAGE, IDENTITIES)
        self.by_kind = {(obj["kind"], obj["metadata"]["name"]): obj for obj in self.objects}

    def test_namespace_and_full_workload_contract(self):
        self.assertTrue(all(obj["metadata"]["namespace"] == "mi-test" for obj in self.objects))
        names = {"mi-core", "mi-gametime", "mi-gameplan", "mi-gamehut", "mi-playerintel", "mi-gateway"}
        self.assertEqual({name for kind, name in self.by_kind if kind == "Deployment"}, names)
        self.assertEqual({name for kind, name in self.by_kind if kind == "Service"}, names)
        self.assertTrue(all(self.by_kind[("Service", name)]["spec"].get("type", "ClusterIP") == "ClusterIP"
                            for name in names))
        self.assertNotIn(("Namespace", "mi-test"), self.by_kind)

    def test_immutable_images_suspended_job_and_existing_secret_refs(self):
        for (kind, name), obj in self.by_kind.items():
            if kind == "Deployment":
                container = obj["spec"]["template"]["spec"]["containers"][0]
                self.assertEqual(container["image"], GATEWAY_IMAGE if name == "mi-gateway" else API_IMAGE)
                self.assertFalse(any(env.get("name") == "GOOGLE_APPLICATION_CREDENTIALS"
                                     for env in container.get("env", [])))
        job = self.by_kind[("CronJob", "mi-playerintel-ingest")]
        self.assertTrue(job["spec"]["suspend"])
        self.assertEqual(job["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["image"], API_IMAGE)
        self.assertEqual(job["spec"]["schedule"], "0 */6 * * *")
        core = self.by_kind[("Deployment", "mi-core")]["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual({ref["secretRef"]["name"] for ref in core["envFrom"]},
                         {"mi-database-auth", "mi-core-config"})
        self.assertFalse(any(kind == "Secret" for kind, _ in self.by_kind))

    def test_service_identity_and_gateway_config(self):
        for name, identity in IDENTITIES.items():
            account = self.by_kind[("ServiceAccount", name)]
            self.assertEqual(account["metadata"]["annotations"]["iam.gke.io/gcp-service-account"], identity)
        gateway = self.by_kind[("ConfigMap", "mi-gateway-config")]
        self.assertIn("upstream mi_playerintel", gateway["data"]["nginx.conf"])

    def test_invalid_inputs_fail_closed(self):
        for namespace, api, gateway, identities in [
            ("INVALID", API_IMAGE, GATEWAY_IMAGE, IDENTITIES),
            ("mi-test", "mi:latest", GATEWAY_IMAGE, IDENTITIES),
            ("mi-test", API_IMAGE, "nginx:latest", IDENTITIES),
            ("mi-test", API_IMAGE, GATEWAY_IMAGE, {}),
            ("mi-test", API_IMAGE, GATEWAY_IMAGE, {**IDENTITIES, "mi-core": "bad"}),
        ]:
            with self.subTest(namespace=namespace, api=api, gateway=gateway), self.assertRaises(ValueError):
                build_objects(namespace, api, gateway, identities)


if __name__ == "__main__":
    unittest.main()
