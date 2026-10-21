"""Safe execution telemetry; never store exception messages or request URLs."""

import json
import logging
import os
import uuid
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Generator

import psycopg2
import requests

logger = logging.getLogger(__name__)


def emit_event(event: str, **values: object) -> None:
    print(json.dumps({"event": event, **values}), flush=True)


@dataclass
class Run:
    run_id: str
    pipeline: str
    scheduled_for: datetime
    target_timestamp: str | None
    started_at: datetime
    trigger: str
    status: str = "running"
    skip_reason: str | None = None
    error_category: str | None = None
    metrics: dict[str, object] = field(default_factory=dict)


_current: ContextVar[Run | None] = ContextVar("pipeline_run", default=None)


def record_metrics(**values: object) -> None:
    run = _current.get()
    if run is not None:
        run.metrics.update(values)


def record_response(response: requests.Response) -> None:
    values: dict[str, object] = {
        "api_http_status": response.status_code,
        "quota_observed_at": datetime.now(timezone.utc).isoformat(),
    }
    for header, key in (
        ("x-requests-remaining", "quota_remaining"),
        ("x-requests-used", "quota_used"),
        ("x-requests-last", "quota_last"),
    ):
        raw = response.headers.get(header)
        if isinstance(raw, str) and raw.isdecimal():
            values[key] = int(raw)
    record_metrics(**values)


def record_skip(reason: str) -> None:
    run = _current.get()
    if run is not None:
        run.status = "skipped"
        run.skip_reason = reason


def _persist(run: Run, *, finished: bool) -> None:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        logger.error("pipeline_telemetry_unavailable run_id=%s reason=MissingDatabaseURL", run.run_id)
        emit_event("pipeline_telemetry_unavailable", run_id=run.run_id,
                   error_category="MissingDatabaseURL", severity="ERROR")
        return
    try:
        with closing(psycopg2.connect(database_url, connect_timeout=10)) as connection:
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL statement_timeout = '10s'")
                    cursor.execute(
                        """
                        INSERT INTO pipeline_ops.runs (
                            run_id, pipeline, scheduled_for, target_timestamp, trigger,
                            started_at, finished_at, status, skip_reason, error_category,
                            metrics, image_version
                        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)
                        ON CONFLICT (run_id) DO UPDATE SET
                            finished_at = EXCLUDED.finished_at,
                            status = EXCLUDED.status,
                            skip_reason = EXCLUDED.skip_reason,
                            error_category = EXCLUDED.error_category,
                            metrics = EXCLUDED.metrics
                        """,
                        (
                            run.run_id, run.pipeline, run.scheduled_for,
                            run.target_timestamp, run.trigger, run.started_at,
                            datetime.now(timezone.utc) if finished else None,
                            run.status, run.skip_reason, run.error_category,
                            json.dumps(run.metrics), os.getenv("PIPELINE_IMAGE_VERSION"),
                        ),
                    )
    except psycopg2.Error as error:
        logger.error(
            "pipeline_telemetry_unavailable run_id=%s reason=%s",
            run.run_id, type(error).__name__,
        )
        emit_event("pipeline_telemetry_unavailable", run_id=run.run_id,
                   error_category=type(error).__name__, severity="ERROR")


@contextmanager
def observe_run(
    pipeline: str, scheduled_for: datetime, target_timestamp: str | None = None
) -> Generator[Run, None, None]:
    run_id = str(uuid.UUID(os.environ["PIPELINE_RUN_ID"])) if os.getenv(
        "PIPELINE_RUN_ID"
    ) else str(uuid.uuid4())
    trigger = os.getenv("PIPELINE_TRIGGER", "manual")
    if trigger not in {"scheduled", "manual"}:
        raise ValueError("PIPELINE_TRIGGER must be scheduled or manual.")
    run = Run(
        run_id, pipeline, scheduled_for, target_timestamp,
        datetime.now(timezone.utc), trigger,
    )
    token = _current.set(run)
    try:
        _persist(run, finished=False)
        emit_event("pipeline_started", run_id=run_id, pipeline=pipeline, severity="INFO")
        try:
            yield run
        except Exception as error:
            # Lifecycle boundary: retain the original exception and exit status.
            run.status = "failed"
            run.error_category = type(error).__name__
            raise
        else:
            if run.status == "running":
                run.status = "succeeded"
        finally:
            _persist(run, finished=True)
            emit_event("pipeline_finished", run_id=run_id, pipeline=pipeline,
                       status=run.status, error_category=run.error_category,
                       severity="ERROR" if run.status == "failed" else "INFO")
    finally:
        _current.reset(token)
