"""Runs the Pulumi program against Pulumi's mocks: no cloud calls, no CLI. Checks what the program
would create, especially the settings the app depends on (Service names, Qdrant URL, secrets)."""
import os
import sys
import unittest

import pulumi

RESOURCES: dict[str, dict] = {}     # "type/name" -> inputs as the program sent them
SECRET_SIG = "4dabf18193072939515e22adb298388d"   # Pulumi's marker for a secret value


class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs):
        outputs = dict(args.inputs)
        if args.typ == "gcp:container/cluster:Cluster":
            outputs.update(endpoint="203.0.113.1", masterAuth={"clusterCaCertificate": "Y2E="})
        if args.typ == "kubernetes:core/v1:Service" and args.inputs["spec"].get("type") == "LoadBalancer":
            outputs["status"] = {"loadBalancer": {"ingress": [{"ip": "203.0.113.7"}]}}
        RESOURCES[f"{args.typ}/{args.name}"] = args.inputs
        return [f"{args.name}_id", outputs]

    def call(self, args: pulumi.runtime.MockCallArgs):
        if args.token == "gcp:secretmanager/getSecretVersion:getSecretVersion":
            return {"secretData": f"value-of-{args.args['secret']}"}
        return {}


pulumi.runtime.set_mocks(Mocks(), project="better-bettor-gke", stack="test", preview=False)
pulumi.runtime.set_all_config({"gcp:project": "test-project", "gcp:region": "us-central1"})
os.environ["IMAGE_TAG"] = "abc1234"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bettor_stack  # noqa: E402  (must come after the mocks are set)


def deployment(name):
    return RESOURCES[f"kubernetes:apps/v1:Deployment/{name}"]


def pod(name):
    return deployment(name)["spec"]["template"]["spec"]


def container(name):
    return pod(name)["containers"][0]


def env(name):
    return {e["name"]: e for e in container(name).get("env", [])}


class StackTests(unittest.TestCase):
    @pulumi.runtime.test
    def test_app_url_is_the_web_load_balancer(self):
        return bettor_stack.app_url.apply(lambda url: self.assertEqual(url, "http://203.0.113.7"))

    @pulumi.runtime.test
    def test_resources(self):
        def check(_):
            self.check_cluster()
            self.check_service_names_match_compose()
            self.check_orchestrator_uses_qdrant_service()
            self.check_images()
            self.check_secrets_come_from_secret_refs()
            self.check_bucket_pods()
            self.check_autoscalers()
            self.check_only_web_is_public()
            self.check_qdrant()
            self.check_resources_set()
            self.check_probes_tolerate_busy_pods()
        return pulumi.Output.all(bettor_stack.web_service.id, bettor_stack.qdrant.id,
                                 bettor_stack.orchestrator.id).apply(check)

    def check_cluster(self):
        cluster = RESOURCES["gcp:container/cluster:Cluster/bettor-cluster"]
        self.assertTrue(cluster["enableAutopilot"])
        self.assertFalse(cluster["deletionProtection"])
        self.assertEqual(cluster["location"], "us-central1")

    def check_service_names_match_compose(self):
        # The apps' default URLs (orchestrator config.py, nginx) use the Docker Compose names.
        for name in ["orchestrator", "etl-worker", "regression-service", "vector-db", "web"]:
            self.assertIn(f"kubernetes:core/v1:Service/{name}", RESOURCES)

    def check_orchestrator_uses_qdrant_service(self):
        e = env("orchestrator")
        self.assertEqual(e["QDRANT_URL"]["value"], "http://vector-db:6333")   # not the embedded store
        self.assertEqual(e["ETL_URL"]["value"], "http://etl-worker:8001")
        self.assertEqual(e["REGRESSION_URL"]["value"], "http://regression-service:8002")
        self.assertNotIn("SERVICE_AUTH", e)                                    # no ID tokens in-cluster
        self.assertEqual(e["GCS_BUCKET"]["value"], "test-project-weekly-plans")
        self.assertEqual(env("web")["API_UPSTREAM"]["value"], "http://orchestrator:8000")

    def check_images(self):
        for name, image in [("orchestrator", "bettor-orchestrator"), ("etl-worker", "bettor-etl"),
                            ("regression-service", "bettor-regression"), ("web", "bettor-web")]:
            self.assertEqual(container(name)["image"],
                             f"us-central1-docker.pkg.dev/test-project/better-bettor/{image}:abc1234")

    def check_secrets_come_from_secret_refs(self):
        for name, keys in [("orchestrator", ["ANTHROPIC_API_KEY", "ACCESS_CODE", "EXA_API_KEY"]),
                           ("etl-worker", ["CFBD_API_KEY"])]:
            for key in keys:
                self.assertNotIn("value", env(name)[key])
                self.assertEqual(env(name)[key]["valueFrom"]["secretKeyRef"]["key"], key)
        # The whole stringData arrives wrapped as a Pulumi secret, so it's encrypted in the state.
        data = RESOURCES["kubernetes:core/v1:Secret/orchestrator-secrets"]["stringData"]
        self.assertEqual(data.get(SECRET_SIG), "1b47061264138c4ac30d75fd1eb44270")
        self.assertEqual(data["value"], {"ANTHROPIC_API_KEY": "value-of-anthropic-api-key",
                                         "ACCESS_CODE": "value-of-app-access-code",
                                         "EXA_API_KEY": "value-of-exa-api-key"})

    def check_bucket_pods(self):
        for name, account in [("etl-worker", "etl-worker"), ("regression-service", "regression-service"),
                              ("orchestrator", "orchestrator")]:
            annotations = deployment(name)["spec"]["template"]["metadata"]["annotations"]
            self.assertEqual(annotations["gke-gcsfuse/volumes"], "true")
            self.assertEqual(pod(name)["serviceAccountName"], account)
        volumes = {v["name"]: v for v in pod("regression-service")["volumes"]}
        self.assertTrue(volumes["data"]["csi"]["readOnly"])
        self.assertIn("only-dir=production", volumes["production"]["csi"]["volumeAttributes"]["mountOptions"])
        self.assertFalse({v["name"]: v for v in pod("etl-worker")["volumes"]}["data"]["csi"]["readOnly"])
        self.assertNotIn("volumes", pod("web"))
        link = RESOURCES["gcp:serviceaccount/iAMMember:IAMMember/orchestrator-workload-identity"]
        self.assertEqual(link["member"], "serviceAccount:test-project.svc.id.goog[bettor/orchestrator]")
        self.assertTrue(link["serviceAccountId"].endswith("bettor-orchestrator@test-project.iam.gserviceaccount.com"))

    def check_autoscalers(self):
        hpa = RESOURCES["kubernetes:autoscaling/v2:HorizontalPodAutoscaler/orchestrator"]["spec"]
        self.assertEqual(hpa["scaleTargetRef"]["name"], "orchestrator")
        self.assertEqual(hpa["minReplicas"], 1)
        self.assertGreaterEqual(hpa["maxReplicas"], 3)
        self.assertEqual(hpa["metrics"][0]["resource"]["name"], "cpu")
        for name in ["orchestrator", "regression-service", "web"]:
            self.assertNotIn("replicas", deployment(name)["spec"])            # the HPA owns it
        self.assertNotIn("kubernetes:autoscaling/v2:HorizontalPodAutoscaler/etl-worker", RESOURCES)

    def check_only_web_is_public(self):
        public = [k for k, v in RESOURCES.items()
                  if k.startswith("kubernetes:core/v1:Service/") and v["spec"].get("type") == "LoadBalancer"]
        self.assertEqual(public, ["kubernetes:core/v1:Service/web"])

    def check_qdrant(self):
        spec = RESOURCES["kubernetes:apps/v1:StatefulSet/vector-db"]["spec"]
        self.assertEqual(spec["template"]["spec"]["containers"][0]["image"], "qdrant/qdrant:v1.12.4")
        self.assertEqual(spec["volumeClaimTemplates"][0]["spec"]["resources"]["requests"]["storage"], "10Gi")

    def check_resources_set(self):
        for name in ["orchestrator", "etl-worker", "regression-service", "web"]:
            res = container(name)["resources"]
            self.assertEqual(res["requests"], res["limits"])

    def check_probes_tolerate_busy_pods(self):
        # The default 1 s timeout had busy orchestrator pods killed during the load test.
        for name in ["orchestrator", "etl-worker", "regression-service", "web"]:
            for probe in ["readinessProbe", "livenessProbe"]:
                self.assertEqual(container(name)[probe]["timeoutSeconds"], 5, f"{name} {probe}")


class KubeconfigTests(unittest.TestCase):
    def test_uses_the_gke_auth_plugin(self):
        text = bettor_stack.make_kubeconfig(["bettor-cluster", "203.0.113.1", "Y2E="])
        self.assertIn("server: https://203.0.113.1", text)
        self.assertIn("command: gke-gcloud-auth-plugin", text)
        self.assertIn("certificate-authority-data: Y2E=", text)


if __name__ == "__main__":
    unittest.main()
