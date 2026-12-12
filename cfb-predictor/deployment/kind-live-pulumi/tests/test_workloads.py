import unittest

from workloads import build_objects, validate_kubeconfig

SERVICE_IPS = {
    "cfb": {name: "10.96.0.1" for name in ["etl-worker", "orchestrator", "regression-service", "vector-db", "web"]},
    "mi": {name: "10.96.0.1" for name in [
        "mi-core", "mi-gamehut", "mi-gameplan", "mi-gametime", "mi-gateway", "mi-playerintel",
    ]},
}


class WorkloadsTest(unittest.TestCase):
    def test_components_keep_live_namespaces_and_secrets_external(self):
        for component, namespace in [("cfb", "bettor"), ("mi", "mi-development")]:
            objects = build_objects(component, SERVICE_IPS[component])
            self.assertTrue(objects)
            self.assertTrue(all(obj["metadata"]["namespace"] == namespace for obj in objects))
            self.assertFalse(any(obj["kind"] in {"Secret", "Namespace"} for obj in objects))

    def test_cfb_preserves_pvcs_and_nodeport(self):
        objects = build_objects("cfb", SERVICE_IPS["cfb"])
        claims = {obj["metadata"]["name"] for obj in objects if obj["kind"] == "PersistentVolumeClaim"}
        self.assertEqual(claims, {"cfb-data", "plans-data"})
        service = next(obj for obj in objects if obj["kind"] == "Service" and obj["metadata"]["name"] == "web")
        self.assertEqual(service["spec"]["ports"][0]["nodePort"], 30300)

    def test_mi_keeps_scheduled_job_and_real_configuration(self):
        objects = build_objects("mi", SERVICE_IPS["mi"])
        cron = next(obj for obj in objects if obj["kind"] == "CronJob")
        self.assertFalse(cron["spec"]["suspend"])
        self.assertEqual(cron["spec"]["concurrencyPolicy"], "Forbid")
        player = next(obj for obj in objects if obj["kind"] == "Deployment"
                      and obj["metadata"]["name"] == "mi-playerintel")
        refs = player["spec"]["template"]["spec"]["containers"][0]["envFrom"]
        self.assertEqual({ref["secretRef"]["name"] for ref in refs},
                         {"mi-dev-database-auth", "mi-playerintel-ai"})

    def test_rejects_nonlocal_config(self):
        with self.assertRaises(ValueError):
            validate_kubeconfig("current-context: production")

    def test_requires_existing_service_addresses(self):
        with self.assertRaises(ValueError):
            build_objects("mi", {})

    def test_deployment_image_overrides_are_scoped_and_validated(self):
        objects = build_objects("mi", SERVICE_IPS["mi"], {"mi-gametime": "mi-split-api:kind-v2"})
        deployments = {obj["metadata"]["name"]: obj for obj in objects if obj["kind"] == "Deployment"}
        self.assertEqual(deployments["mi-gametime"]["spec"]["template"]["spec"]["containers"][0]["image"],
                         "mi-split-api:kind-v2")
        self.assertEqual(deployments["mi-playerintel"]["spec"]["template"]["spec"]["containers"][0]["image"],
                         "mi-split-api:local")
        for overrides in [{"not-a-deployment": "image:tag"}, {"mi-gametime": "bad image"}]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                build_objects("mi", SERVICE_IPS["mi"], overrides)


if __name__ == "__main__":
    unittest.main()
