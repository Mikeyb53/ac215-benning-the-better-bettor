import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "host_observer", Path(__file__).resolve().parents[1] / "deploy" / "host-observer.py"
)
assert spec is not None and spec.loader is not None
observer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(observer)


class HostObserverTests(unittest.TestCase):
    def test_independent_outcome_file_survives_database_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            with (
                patch.object(observer, "EVENT_FILE", path),
                patch.object(observer, "collect", return_value={"timers": {}}),
                patch.object(observer.subprocess, "run", return_value=Mock(returncode=1)),
            ):
                self.assertEqual(observer.snapshot(), 1)
            events = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(events[0]["event"], "host_snapshot")
        self.assertEqual(events[1]["event"], "host_snapshot_persist_failed")

    @patch.object(observer, "emit")
    @patch.object(observer.subprocess, "run")
    def test_launcher_propagates_failure_and_correlates_safe_events(self, run, emit):
        run.return_value = Mock(returncode=17, stdout="not-json\n")
        self.assertEqual(observer.run_job("odds"), 17)
        run_id = emit.call_args_list[0].args[0]["run_id"]
        self.assertIn(f"PIPELINE_RUN_ID={run_id}", run.call_args.args[0])
        self.assertEqual(emit.call_args.args[0]["exit_status"], 17)

    @patch.object(observer, "emit")
    @patch.object(observer.subprocess, "run", side_effect=subprocess.TimeoutExpired("docker", 90))
    @patch.object(observer, "collect", return_value={})
    def test_snapshot_timeout_is_explicit(self, collect, run, emit):
        self.assertEqual(observer.snapshot(), 1)
        self.assertEqual(emit.call_args.args[0]["error_category"], "TimeoutExpired")


if __name__ == "__main__":
    unittest.main()
