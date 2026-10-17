import contextlib
import io
import os
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import psycopg2

from odds_pipeline import observability


class ObservabilityTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 10, 15, 12, 15, tzinfo=timezone.utc)

    @patch.dict(os.environ, {}, clear=True)
    @patch("odds_pipeline.observability._persist")
    def test_success_records_and_resets_context(self, persist):
        states = []
        persist.side_effect = lambda run, **kw: states.append((run.status, kw["finished"]))
        with contextlib.redirect_stdout(io.StringIO()):
            with observability.observe_run("odds", self.now) as run:
                observability.record_metrics(snapshots_written=205)
        self.assertEqual(states, [("running", False), ("succeeded", True)])
        self.assertEqual(run.metrics["snapshots_written"], 205)
        self.assertIsNone(observability._current.get())

    @patch.dict(os.environ, {}, clear=True)
    @patch("odds_pipeline.observability._persist")
    def test_failure_keeps_only_safe_category_and_original_exception(self, persist):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            with self.assertRaisesRegex(RuntimeError, "private-token"):
                with observability.observe_run("scores", self.now) as run:
                    raise RuntimeError("private-token")
        self.assertEqual(run.status, "failed")
        self.assertEqual(run.error_category, "RuntimeError")
        self.assertNotIn("private-token", output.getvalue())

    @patch.dict(os.environ, {}, clear=True)
    @patch("odds_pipeline.observability._persist")
    def test_skip_and_quota_unknown_are_not_success_or_zero(self, persist):
        response = MagicMock(status_code=200)
        response.headers = {"x-requests-remaining": "123", "x-requests-used": "bad"}
        with contextlib.redirect_stdout(io.StringIO()):
            with observability.observe_run("scores", self.now) as run:
                observability.record_response(response)
                observability.record_skip("no_active_games")
        self.assertEqual(run.status, "skipped")
        self.assertEqual(run.metrics["quota_remaining"], 123)
        self.assertNotIn("quota_used", run.metrics)
        self.assertNotIn("scores_written", run.metrics)

    @patch.dict(os.environ, {"DATABASE_URL": "postgresql://test"}, clear=True)
    @patch("odds_pipeline.observability.psycopg2.connect")
    def test_telemetry_outage_is_explicit_but_does_not_block_ingestion(self, connect):
        connect.side_effect = psycopg2.OperationalError("private-token")
        output = io.StringIO()
        with self.assertLogs("odds_pipeline.observability", level="ERROR") as logs:
            with contextlib.redirect_stdout(output):
                with observability.observe_run("odds", self.now) as run:
                    observability.record_metrics(games_written=1)
        self.assertEqual(run.status, "succeeded")
        self.assertEqual(connect.call_count, 2)
        self.assertIn("pipeline_telemetry_unavailable", output.getvalue())
        self.assertNotIn("private-token", output.getvalue() + str(logs.output))


if __name__ == "__main__":
    unittest.main()
