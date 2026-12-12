import unittest

from fixtures import build_objects, validate_kubeconfig


class FixtureTests(unittest.TestCase):
    def test_isolated_mi_fixture(self):
        objects = build_objects("mi", "mi-pulumi-test", "mi-pulumi-test")
        self.assertTrue(all(obj["metadata"]["namespace"] == "mi-pulumi-test" for obj in objects))
        self.assertEqual(len([obj for obj in objects if obj["kind"] == "Deployment"]), 6)
        job = next(obj for obj in objects if obj["kind"] == "CronJob")
        self.assertTrue(job["spec"]["suspend"])
        self.assertTrue(all(obj["spec"].get("type", "ClusterIP") == "ClusterIP"
                            for obj in objects if obj["kind"] == "Service"))
        for obj in objects:
            if obj["kind"] == "Deployment" and obj["metadata"]["name"] != "mi-gateway":
                container = obj["spec"]["template"]["spec"]["containers"][0]
                self.assertIn("service_fixture:create_fixture_app", container["command"])
                self.assertNotIn("envFrom", container)

    def test_cfb_uses_fixture_gateway_and_placeholder_keys(self):
        objects = build_objects("cfb", "bettor-pulumi-test", "mi-pulumi-test")
        self.assertTrue(all(obj["metadata"]["namespace"] == "bettor-pulumi-test" for obj in objects))
        orchestrator = next(obj for obj in objects if obj["kind"] == "Deployment"
                            and obj["metadata"]["name"] == "orchestrator")
        env = {item["name"]: item.get("value") for item in
               orchestrator["spec"]["template"]["spec"]["containers"][0]["env"]}
        self.assertEqual(env["PLAYERINTEL_API_URL"], "http://mi-gateway.mi-pulumi-test.svc.cluster.local:8080")
        self.assertEqual(env["SUBSCRIBER_API_URL"], env["PLAYERINTEL_API_URL"])
        for obj in objects:
            if obj["kind"] == "Secret":
                self.assertEqual(set(obj["stringData"].values()), {"fixture-not-a-valid-key"})

    def test_rejects_live_namespaces(self):
        for args in [("mi", "mi-development", "mi-development"),
                     ("cfb", "bettor", "mi-pulumi-test"),
                     ("cfb", "bettor-pulumi-test", "mi-development"),
                     ("cfb", "same", "same")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                build_objects(*args)

    def test_rejects_nonlocal_context(self):
        with self.assertRaises(ValueError):
            validate_kubeconfig("current-context: production")


if __name__ == "__main__":
    unittest.main()
