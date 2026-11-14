import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models

os.environ.setdefault("ANTHROPIC_API_KEY", "test-key")

import app.main as main
from app import clients, config, storage, vectorstore


def memory_client() -> QdrantClient:
    client = QdrantClient(":memory:")
    client.set_model(config.EMBEDDING_MODEL)
    return client


class AccessCodeTests(unittest.TestCase):
    def test_no_code_configured_means_open(self):
        with patch.object(config, "ACCESS_CODE", ""):
            main.require_code("")

    def test_right_code_passes_and_wrong_code_is_refused(self):
        with patch.object(config, "ACCESS_CODE", "letmein"):
            main.require_code("letmein")
            for wrong in ("", "nope"):
                with self.assertRaises(HTTPException) as raised:
                    main.require_code(wrong)
                self.assertEqual(raised.exception.status_code, 401)

    def test_costly_endpoints_are_guarded_over_http_and_reads_are_not(self):
        http = TestClient(main.app)
        with patch.object(config, "ACCESS_CODE", "letmein"):
            for path, body in (("/predict", {"home_team": "A", "away_team": "B"}), ("/week", {}),
                               ("/lock", {"week": {}, "allocation": {}}), ("/grade", {})):
                self.assertEqual(http.post(path, json=body).status_code, 401, path)
            self.assertEqual(http.get("/health").status_code, 200)
            self.assertTrue(http.get("/status").json()["access_code_required"])


class StatusAndCalibrationTests(unittest.TestCase):
    def test_a_zero_weight_calibration_turns_on_paper_mode(self):
        calibration = {"season": 2025, "model_weight": 0.0}
        with patch.object(config, "PAPER_MODE", True), patch.object(config, "CALIBRATION", calibration):
            status = TestClient(main.app).get("/status").json()
        self.assertTrue(status["paper_mode"])
        self.assertEqual(status["backtest_season"], 2025)
        self.assertEqual(status["settings"]["model_weight"], config.MODEL_WEIGHT)

    def test_reads_the_promoted_calibration_and_survives_a_missing_file(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "calibration.json"
            path.write_text(json.dumps({"margin_sd": 17.05, "home_field_pts": 3.65}))
            with patch.object(config, "CALIBRATION_PATH", str(path)):
                self.assertEqual(config._load_calibration()["margin_sd"], 17.05)
            with patch.object(config, "CALIBRATION_PATH", str(Path(d) / "missing.json")):
                self.assertEqual(config._load_calibration(), {})


class ServiceAuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_calls_are_signed_only_when_service_auth_is_on(self):
        with patch.object(clients, "_id_token", return_value="tok") as token:
            with patch.object(config, "SERVICE_AUTH", False):
                async with await clients._client("https://etl", clients.TIMEOUT) as c:
                    self.assertNotIn("authorization", c.headers)
            with patch.object(config, "SERVICE_AUTH", True):
                async with await clients._client("https://etl", clients.TIMEOUT) as c:
                    self.assertEqual(c.headers["authorization"], "Bearer tok")
        token.assert_called_once_with("https://etl")

    async def test_calls_that_wait_on_cfbd_get_the_long_timeout(self):
        timeouts = {}

        async def fake_client(url, timeout):
            body = {"documents": [], "games": [], "rows": 0}
            transport = httpx.MockTransport(lambda r: (timeouts.__setitem__(r.url.path, timeout),
                                                       httpx.Response(200, json=body))[1])
            return httpx.AsyncClient(transport=transport)

        with patch.object(clients, "_client", fake_client):
            await clients.etl_ingest(["Ohio State"], 2026)
            await clients.etl_refresh(2026)
            await clients.etl_slate(2026, None)
            await clients.etl_odds("Ohio State", "Michigan", 2026)
        # /ingest and /refresh re-scrape CFBD; /slate makes several CFBD calls, each retried
        for path in ("/ingest", "/refresh", "/slate"):
            self.assertIs(timeouts[path], clients.SLATE_TIMEOUT, path)
        self.assertIs(timeouts["/odds"], clients.TIMEOUT)

    def test_id_tokens_are_reused_until_they_near_expiry(self):
        clients._tokens["https://etl"] = ("cached", 9e12)
        self.addCleanup(clients._tokens.clear)
        self.assertEqual(clients._id_token("https://etl"), "cached")


class EmbeddedVectorStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(storage, "_store", storage.LocalStore(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_snapshot_restores_points_and_filters_into_a_new_process(self):
        first = memory_client()
        params = first.get_fastembed_vector_params()
        name = next(iter(params))
        first.create_collection(config.COLLECTION, vectors_config=params)
        first.upsert(config.COLLECTION, points=[
            models.PointStruct(id=i + 1, vector={name: [0.1 * (i + 1)] * params[name].size},
                               payload={"document": f"doc {i}", "team": "Ohio State" if i else "Michigan", "season": 2026})
            for i in range(3)])
        with patch.object(vectorstore, "client", first):
            vectorstore.save_snapshot()

        second = memory_client()
        with patch.object(vectorstore, "client", second):
            self.assertEqual(vectorstore.load_snapshot(), 3)
        records, _ = second.scroll(config.COLLECTION, scroll_filter=models.Filter(must=[
            models.FieldCondition(key="team", match=models.MatchValue(value="Michigan"))]), with_payload=True)
        self.assertEqual([r.payload["document"] for r in records], ["doc 0"])

    def test_no_snapshot_starts_empty(self):
        with patch.object(vectorstore, "client", memory_client()):
            self.assertEqual(vectorstore.load_snapshot(), 0)


class StructuredLoggingTests(unittest.TestCase):
    def test_events_become_json_with_severity_and_fields(self):
        import io
        import logging
        from app import cloud_logging
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(cloud_logging.JsonFormatter())
        log = logging.getLogger("test-structured")
        log.addHandler(handler)
        self.addCleanup(log.removeHandler, handler)
        cloud_logging.event(log, "plan_locked", "locked week 9", logging.WARNING, week=9, bets=3)
        entry = json.loads(stream.getvalue())
        self.assertEqual(entry, {"severity": "WARNING", "message": "locked week 9", "logger": "test-structured",
                                 "event": "plan_locked", "week": 9, "bets": 3})

    def test_an_upstream_failure_is_logged_and_becomes_a_502(self):
        error = httpx.ConnectError("offline", request=httpx.Request("GET", "https://etl/slate"))
        with self.assertLogs("orchestrator", "WARNING") as logs:
            raised = main._upstream_error(error)
        self.assertEqual(raised.status_code, 502)
        self.assertEqual(logs.records[0].fields, {"event": "upstream_error", "url": "https://etl/slate"})


if __name__ == "__main__":
    unittest.main()
