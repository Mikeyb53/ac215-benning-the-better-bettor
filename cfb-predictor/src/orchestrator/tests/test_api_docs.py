"""The published API contract: what /docs and /openapi.json show, and that the access code
works the way the docs describe (an X-Access-Code header, entered with Swagger's Authorize)."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

import app.main as main
from app import config, storage

GUARDED = {("post", "/predict"), ("post", "/predict/stream"), ("post", "/ask"),
           ("post", "/lock"), ("post", "/grade")}
SUBSCRIBER_OR_CODE = {("post", "/week"), ("get", "/week-windows")}
OPEN = {("get", "/health"), ("get", "/status"), ("get", "/team-colors"),
        ("get", "/playerintel/injuries"),
        ("post", "/allocate"), ("get", "/performance")}
# Market-intelligence tools: signed in with Google (passed through), not the access code
SUBSCRIBER = {("get", "/subscriber/config"), ("get", "/subscriber/me"), ("post", "/subscriber/signup"),
              ("post", "/subscriber/askmike"), ("post", "/subscriber/coach-analysis"),
              ("get", "/subscriber/gameday/games"), ("get", "/subscriber/gameday/games/{game_id}"),
              ("get", "/subscriber/gameday/games/{game_id}/odds-history"),
              ("post", "/subscriber/gameplan/preview"), ("get", "/subscriber/gameplan/plans"),
              ("post", "/subscriber/gameplan/plans"), ("get", "/subscriber/gameplan/plans/{plan_id}"),
              ("get", "/subscriber/gameplan/plans/{plan_id}/results")}


class OpenApiTests(unittest.TestCase):
    def setUp(self):
        self.http = TestClient(main.app)
        self.schema = self.http.get("/openapi.json").json()

    def operations(self):
        for path, methods in self.schema["paths"].items():
            for method, op in methods.items():
                yield (method, path), op

    def test_the_interactive_docs_are_served(self):
        for page in ("/docs", "/redoc"):
            response = self.http.get(page)
            self.assertEqual(response.status_code, 200, page)
            self.assertIn("text/html", response.headers["content-type"])
        self.assertEqual(self.schema["info"]["title"], "The Better Bettor API")

    def test_every_endpoint_is_listed_with_a_tag_summary_and_description(self):
        listed = {key for key, _ in self.operations()}
        self.assertEqual(listed, GUARDED | OPEN | SUBSCRIBER | SUBSCRIBER_OR_CODE)       # the web page itself ("/") stays out
        tags = {t["name"] for t in self.schema["tags"]}
        for key, op in self.operations():
            self.assertTrue(op.get("summary"), key)
            self.assertTrue(op.get("description"), key)
            self.assertTrue(set(op["tags"]) <= tags, key)

    def test_guarded_endpoints_declare_the_access_code_and_its_errors(self):
        scheme = self.schema["components"]["securitySchemes"]["APIKeyHeader"]
        self.assertEqual((scheme["type"], scheme["in"], scheme["name"]), ("apiKey", "header", "X-Access-Code"))
        for key, op in self.operations():
            if key in GUARDED:
                self.assertEqual(op.get("security"), [{"APIKeyHeader": []}], key)
                self.assertIn("401", op["responses"], key)
                self.assertIn("502", op["responses"], key)
            elif key in SUBSCRIBER_OR_CODE:
                self.assertEqual(op.get("security"), [{"APIKeyHeader": []}, {"HTTPBearer": []}], key)
                self.assertIn("401", op["responses"], key)
                self.assertIn("502", op["responses"], key)
            else:
                self.assertNotIn("security", op, key)
        lock = self.schema["paths"]["/lock"]["post"]
        self.assertIn("409", lock["responses"])
        self.assertIn("502", self.schema["paths"]["/team-colors"]["get"]["responses"])

    def test_every_request_field_is_described(self):
        for name in ("PredictRequest", "WeekRequest", "AllocateRequest", "LockRequest", "GradeRequest"):
            model = self.schema["components"]["schemas"][name]
            for field, spec in model["properties"].items():
                self.assertTrue(spec.get("description"), f"{name}.{field}")
        season = self.schema["paths"]["/performance"]["get"]["parameters"][0]
        self.assertEqual((season["name"], season["schema"]["default"]), ("season", 2026))

    def test_request_limits_are_part_of_the_contract(self):
        allocate = self.schema["components"]["schemas"]["AllocateRequest"]
        self.assertEqual(set(allocate["required"]), {"bankroll", "opportunities"})
        self.assertEqual(allocate["properties"]["bankroll"]["exclusiveMinimum"], 0)
        self.assertEqual(allocate["properties"]["max_bet_pct"]["maximum"], 1)


class AccessCodeHeaderTests(unittest.TestCase):
    def test_the_header_from_the_docs_unlocks_a_guarded_endpoint(self):
        http = TestClient(main.app)
        with patch.object(config, "ACCESS_CODE", "letmein"), \
             patch.object(storage, "list_paths", return_value=[]):
            self.assertEqual(http.post("/grade", json={}).status_code, 401)
            self.assertEqual(http.post("/grade", json={}, headers={"X-Access-Code": "nope"}).status_code, 401)
            response = http.post("/grade", json={}, headers={"X-Access-Code": "letmein"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["season"], 2026)

    def test_invalid_requests_get_a_422_with_the_field_named(self):
        response = TestClient(main.app).post("/allocate", json={"bankroll": -5, "opportunities": []})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"][0]["loc"], ["body", "bankroll"])


if __name__ == "__main__":
    unittest.main()
