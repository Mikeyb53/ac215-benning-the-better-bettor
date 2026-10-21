#!/usr/bin/env python3
"""Host-only collection: no Docker socket or systemctl access in the web app."""

import argparse
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

COMPOSE = [
    "/usr/bin/docker", "compose", "--env-file", "/etc/bettor-ingestion/compose.env",
    "-f", "/opt/bettor-ingestion/compose.yaml",
]
EVENT_FILE = Path("/var/log/bettor-ingestion/events.jsonl")


def emit(event: dict) -> None:
    event["observed_at"] = datetime.now(timezone.utc).isoformat()
    line = json.dumps(event)
    print(line, flush=True)
    with EVENT_FILE.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


def properties(unit: str, names: tuple[str, ...]) -> dict[str, str]:
    result = subprocess.run(
        ["/usr/bin/systemctl", "show", unit, "--no-pager",
         *[f"--property={name}" for name in names]],
        capture_output=True, text=True, timeout=10, check=True,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def collect() -> dict:
    timers = {}
    services = {}
    for job in ("odds", "scores"):
        timer = properties(
            f"bettor-{job}.timer",
            ("UnitFileState", "ActiveState", "LastTriggerUSec", "NextElapseUSecRealtime"),
        )
        timers[job] = {
            "enabled": timer.get("UnitFileState"),
            "active": timer.get("ActiveState"),
            "last_trigger": timer.get("LastTriggerUSec"),
            "next_trigger": timer.get("NextElapseUSecRealtime"),
        }
    for job, unit in (
        ("odds", "bettor-ingestion@odds.service"),
        ("scores", "bettor-ingestion@scores.service"),
        ("proxy", "bettor-proxy.service"),
    ):
        service = properties(unit, ("ActiveState", "Result", "ExecMainStatus"))
        services[job] = {
            "active_state": service.get("ActiveState"), "result": service.get("Result"),
            "exec_status": service.get("ExecMainStatus"),
        }
    return {"timers": timers, "services": services}


def snapshot() -> int:
    try:
        details = collect()
    except (subprocess.SubprocessError, OSError) as error:
        emit({"event": "host_collection_failed", "severity": "ERROR",
              "error_category": type(error).__name__})
        return 1
    event = {"event": "host_snapshot", "details": details, "severity": "INFO"}
    emit(event)
    try:
        result = subprocess.run(
            [*COMPOSE, "run", "--rm", "--no-deps", "-T", "scores",
             "-m", "odds_pipeline.host_observations"],
            input=json.dumps(event), text=True, timeout=90,
        )
    except (subprocess.SubprocessError, OSError) as error:
        emit({"event": "host_snapshot_persist_failed", "severity": "ERROR",
              "error_category": type(error).__name__})
        return 1
    if result.returncode:
        emit({"event": "host_snapshot_persist_failed", "severity": "ERROR",
              "exit_status": result.returncode})
    return result.returncode


def run_job(job: str) -> int:
    run_id = str(uuid.uuid4())
    emit({"event": "host_job_started", "pipeline": job, "run_id": run_id, "severity": "INFO"})
    try:
        result = subprocess.run(
            [*COMPOSE, "run", "--rm", "--no-deps", "--name", f"bettor-{job}",
             "-T", "-e", f"PIPELINE_RUN_ID={run_id}", "-e", "PIPELINE_TRIGGER=scheduled", job],
            timeout=540, stdout=subprocess.PIPE, text=True,
        )
        code = result.returncode
        # Only copy the application's allowlisted safe events, never raw output.
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and event.get("event") in {
                "pipeline_started", "pipeline_finished", "pipeline_telemetry_unavailable"
            }:
                emit(event)
    except (subprocess.SubprocessError, OSError) as error:
        emit({"event": "host_job_failed", "pipeline": job, "run_id": run_id,
              "severity": "ERROR", "error_category": type(error).__name__})
        return 1
    emit({"event": "host_job_finished", "pipeline": job, "run_id": run_id,
          "exit_status": code, "severity": "INFO" if code == 0 else "ERROR"})
    return code if code >= 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("snapshot", "odds", "scores", "dependency-failure"))
    args = parser.parse_args()
    if args.action == "dependency-failure":
        emit({"event": "host_dependency_failed", "unit": os.getenv("FAILED_UNIT", "unknown"),
              "severity": "ERROR"})
        return 0
    return snapshot() if args.action == "snapshot" else run_job(args.action)


if __name__ == "__main__":
    sys.exit(main())
