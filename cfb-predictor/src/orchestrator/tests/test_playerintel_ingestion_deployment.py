"""Exercise production PlayerIntel job provisioning without cloud calls."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "deploy_playerintel_ingestion.sh"
FAKE_GCLOUD = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
state_file = Path(os.environ["MOCK_STATE"])
state = json.loads(state_file.read_text())
state.append(args)
state_file.write_text(json.dumps(state))
env = {
    "CLOUD_SQL_INSTANCE": "ac215-l3d-labs:us-east1:l3d-labs-database",
    "DATABASE_NAME": "bettor_db",
    "DATABASE_USER": "runtime",
    "GOOGLE_CLOUD_PROJECT": "ac215-l3d-labs",
    "GOOGLE_CLOUD_REGION": "us-west1",
    "GEMINI_MODEL": "model",
    "RAG_CORPUS_RESOURCE_NAME": "analyst",
    "PLAYERINTEL_RAG_CORPUS": "player",
    "PLAYERINTEL_RAG_BUCKET": "bucket",
}
if os.environ.get("MISSING_ENV"):
    del env["PLAYERINTEL_RAG_BUCKET"]
if os.environ.get("SAME_CORPUS"):
    env["PLAYERINTEL_RAG_CORPUS"] = "analyst"
if args[:3] == ["run", "services", "describe"]:
    print(json.dumps({"status": {"traffic": [{"revisionName": "player-123", "percent": 100}]}}))
elif args[:3] == ["run", "revisions", "describe"]:
    print(json.dumps({
        "status": {"imageDigest": os.environ.get(
            "REVISION_IMAGE", "us-east1-docker.pkg.dev/ac215-l3d-labs/repo/market-intel@sha256:" + "a" * 64)},
        "spec": {"serviceAccountName": "market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com",
                 "containers": [{"env": [{"name": k, "value": v} for k, v in env.items()]}]},
    }))
elif args[:3] == ["scheduler", "jobs", "list"]:
    print(json.dumps([{"name": "projects/p/locations/us-east1/jobs/market-intel-playerintel-ingest",
                       "state": os.environ.get("SCHEDULE_STATE", "ENABLED")}]
                     if os.environ.get("EXISTING") else []))
elif args[:3] == ["run", "jobs", "execute"] and os.environ.get("FAIL_EXECUTE"):
    sys.exit(1)
'''

FAKE_DOCKER = r'''#!/usr/bin/env python3
import json
import os
import sys

if sys.argv[1:4] != ["buildx", "imagetools", "inspect"]:
    sys.exit(2)
if os.environ.get("FAIL_INSPECT"):
    sys.exit(1)
print(os.environ.get("IMAGE_INDEX", json.dumps({
    "manifests": [{"digest": "sha256:" + "b" * 64, "platform": {"os": "linux", "architecture": "amd64"}}]
})))
'''


class PlayerintelIngestionDeploymentTests(unittest.TestCase):
    def run_deploy(self, **overrides):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            state = root / "state.json"
            state.write_text("[]")
            command = root / "gcloud"
            command.write_text(FAKE_GCLOUD)
            command.chmod(0o755)
            docker = root / "docker"
            docker.write_text(FAKE_DOCKER)
            docker.chmod(0o755)
            env = {
                **os.environ,
                "PATH": f"{root}:{os.environ['PATH']}",
                "MOCK_STATE": str(state),
                "PROJECT_ID": "ac215-l3d-labs",
                "REGION": "us-east1",
                "EXPECTED_PLAYERINTEL_REVISION": "player-123",
                "EXPECTED_MI_IMAGE": "us-east1-docker.pkg.dev/ac215-l3d-labs/repo/market-intel@sha256:" + "a" * 64,
                **overrides,
            }
            result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
            return result, json.loads(state.read_text())

    def test_create_executes_before_creating_schedule(self):
        result, calls = self.run_deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        deploy = next(c for c in calls if c[:3] == ["run", "jobs", "deploy"])
        execute = next(c for c in calls if c[:3] == ["run", "jobs", "execute"])
        schedule = next(c for c in calls if c[:4] == ["scheduler", "jobs", "create", "http"])
        self.assertLess(calls.index(deploy), calls.index(execute))
        self.assertLess(calls.index(execute), calls.index(schedule))
        self.assertIn("--wait", execute)
        self.assertIn("--max-retries=0", deploy)
        self.assertIn("--tasks=1", deploy)
        self.assertTrue(any("@sha256:" in arg for arg in deploy))
        self.assertIn("--schedule=0 */6 * * *", schedule)
        self.assertIn("--time-zone=Etc/UTC", schedule)
        self.assertIn("--max-retry-attempts=0", schedule)
        self.assertTrue(any(arg.startswith("--oauth-service-account-email=") for arg in schedule))
        self.assertIn("--headers=Content-Type=application/json", schedule)

    def test_existing_schedule_paused_until_execution_and_update_succeed(self):
        result, calls = self.run_deploy(EXISTING="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        pause = next(i for i, c in enumerate(calls) if c[:3] == ["scheduler", "jobs", "pause"])
        execute = next(i for i, c in enumerate(calls) if c[:3] == ["run", "jobs", "execute"])
        update = next(i for i, c in enumerate(calls) if c[:4] == ["scheduler", "jobs", "update", "http"])
        resume = next(i for i, c in enumerate(calls) if c[:3] == ["scheduler", "jobs", "resume"])
        self.assertLess(pause, execute)
        self.assertLess(execute, update)
        self.assertLess(update, resume)
        self.assertIn("--update-headers=Content-Type=application/json", calls[update])

    def test_failed_execution_does_not_enable_schedule(self):
        result, calls = self.run_deploy(EXISTING="1", FAIL_EXECUTE="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("production services may already be live", result.stderr)
        self.assertTrue(any(c[:3] == ["scheduler", "jobs", "pause"] for c in calls))
        self.assertFalse(any(c[:3] in (["scheduler", "jobs", "resume"], ["scheduler", "jobs", "update"])
                             for c in calls))

    def test_retry_resumes_an_already_paused_schedule(self):
        result, calls = self.run_deploy(EXISTING="1", SCHEDULE_STATE="PAUSED")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(c[:3] == ["scheduler", "jobs", "pause"] for c in calls))
        self.assertTrue(any(c[:3] == ["scheduler", "jobs", "resume"] for c in calls))

    def test_promoted_platform_digest_is_accepted_when_in_release_index(self):
        image = "us-east1-docker.pkg.dev/ac215-l3d-labs/repo/market-intel@sha256:" + "b" * 64
        result, calls = self.run_deploy(REVISION_IMAGE=image)
        self.assertEqual(result.returncode, 0, result.stderr)
        deploy = next(c for c in calls if c[:3] == ["run", "jobs", "deploy"])
        self.assertIn("--image=" + image, deploy)

    def test_unrelated_or_unverifiable_platform_digest_is_rejected(self):
        image = "us-east1-docker.pkg.dev/ac215-l3d-labs/repo/market-intel@sha256:" + "b" * 64
        for override in (
            {"REVISION_IMAGE": image, "IMAGE_INDEX": '{"manifests":[]}'},
            {"REVISION_IMAGE": image, "FAIL_INSPECT": "1"},
            {"REVISION_IMAGE": image, "IMAGE_INDEX": "invalid"},
            {"REVISION_IMAGE": image, "IMAGE_INDEX": json.dumps({"manifests": [
                {"digest": "sha256:" + "b" * 64, "platform": {"os": "linux", "architecture": "arm64"}}
            ]})},
            {"REVISION_IMAGE": "us-east1-docker.pkg.dev/ac215-l3d-labs/other/market-intel@sha256:" + "b" * 64},
        ):
            with self.subTest(override=override):
                result, calls = self.run_deploy(**override)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(c[:3] == ["run", "jobs", "deploy"] for c in calls))

    def test_invalid_configuration_prevents_provisioning(self):
        for override in ({"MISSING_ENV": "1"}, {"SAME_CORPUS": "1"}, {"PROJECT_ID": "bettor-project"},
                         {"EXPECTED_MI_IMAGE": "other"}, {"EXPECTED_PLAYERINTEL_REVISION": "other"}):
            with self.subTest(override=override):
                result, calls = self.run_deploy(**override)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(any(c[:3] == ["run", "jobs", "deploy"] for c in calls))


if __name__ == "__main__":
    unittest.main()
