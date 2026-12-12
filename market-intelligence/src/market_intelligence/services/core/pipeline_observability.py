"""Read-only, bounded queries and health interpretation for pipeline telemetry."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
import re
from threading import Lock
from time import monotonic
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel

from market_intelligence.shared.database import Database

UTC = timezone.utc
RUN_COLUMNS = (
    "run_id", "pipeline", "scheduled_for", "target_timestamp", "trigger",
    "started_at", "finished_at", "status", "skip_reason", "error_category",
    "metrics", "image_version",
)
METRIC_KEYS = (
    "records_received", "games_written", "snapshots_written", "scores_written",
    "requested_snapshot", "returned_snapshot", "api_http_status",
    "quota_remaining", "quota_used", "quota_last", "quota_observed_at",
    "api_fetched_at", "write_committed_at",
    "polling_mode", "days_from",
)

PipelineName = Literal["odds", "scores"]
RunStatus = Literal["running", "succeeded", "skipped", "failed"]


class PipelineRunResponse(BaseModel):
    run_id: UUID
    pipeline: PipelineName
    scheduled_for: datetime
    target_timestamp: datetime | None = None
    trigger: Literal["scheduled", "manual"]
    started_at: datetime
    finished_at: datetime | None = None
    status: RunStatus
    skip_reason: str | None = None
    error_category: str | None = None
    metrics: dict[str, int | float | str | None]
    image_version: str | None = None


class PipelineRunsResponse(BaseModel):
    items: list[PipelineRunResponse]
    limit: int
    offset: int
    has_more: bool


class PipelineStateResponse(BaseModel):
    latest_attempt: PipelineRunResponse | None
    last_evaluation: PipelineRunResponse | None
    last_successful_fetch: PipelineRunResponse | None
    last_write: PipelineRunResponse | None
    schedule_health: Literal[
        "unknown", "interrupted_unknown", "overdue", "failed", "running", "within_grace", "healthy"
    ]
    fetch_freshness: Literal["unknown", "fresh", "within_grace", "stale"]
    current_target: datetime | None
    latest_due: datetime
    next_expected_tick: datetime
    evaluation_deadline: datetime
    required_evaluation: datetime
    fetch_cadence_minutes: int
    fetch_grace_minutes: int
    interrupted: bool


class CoverageResponse(BaseModel):
    latest_snapshot: datetime | None
    games_at_snapshot: int | None
    bookmakers_at_snapshot: int | None
    active_games: int
    unresolved_older_than_6h: int
    future_games: int


class QuotaResponse(BaseModel):
    remaining: str | int | None
    used: str | int | None
    last: str | int | None
    observed_at: datetime | None


class HostResponse(BaseModel):
    state: Literal["unknown", "fresh", "stale", "collection_error"]
    observed_at: datetime | None
    source: str | None = None
    timers: dict[str, dict[str, str | bool | int | None]] | None
    services: dict[str, dict[str, str | bool | int | None]] | None
    collection_error: bool | None


class PipelineSummaryResponse(BaseModel):
    generated_at: datetime
    cache_seconds: float
    pipelines: dict[PipelineName, PipelineStateResponse]
    coverage: CoverageResponse
    quota: QuotaResponse
    host: HostResponse


class PipelineRepository(Protocol):
    def summary(self) -> dict: ...

    def list_runs(
        self, *, pipeline: str | None, status: str | None,
        start_date: date | None, end_date: date | None, limit: int, offset: int,
    ) -> dict: ...

    def get_run(self, run_id: str) -> dict | None: ...


def _timestamp(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.astimezone(UTC)


def _run(row) -> dict | None:
    if row is None:
        return None
    result = dict(zip(RUN_COLUMNS, row))
    result["run_id"] = str(result["run_id"])
    metrics = result.get("metrics") or {}
    result["metrics"] = {key: metrics[key] for key in METRIC_KEYS if key in metrics}
    # Error messages, tracebacks, and arbitrary JSON never belong in this API.
    category = result.get("error_category")
    if category and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,119}", category):
        result["error_category"] = "UnknownError"
    return result


def pipeline_health(
    pipeline: str, *, now: datetime, latest: dict | None,
    last_success: dict | None, active_games: int,
) -> dict:
    """Schedule evaluation and provider-fetch freshness are independent signals."""
    noon = datetime.combine(now.date(), time(12), UTC)
    target = noon if now >= noon else noon - timedelta(days=1)
    if pipeline == "odds":
        due = noon + timedelta(minutes=15)
        if now < due:
            due -= timedelta(days=1)
        deadline = due + timedelta(minutes=15)
        fetch_deadline = target + timedelta(minutes=30)
        cadence = 1440
    else:
        due = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
        deadline = due + timedelta(minutes=20)
        cadence = 15 if active_games else 60
        fetch_deadline = None
    # The most recent slot whose grace has expired must have been evaluated.
    required_slot = due
    if pipeline == "scores":
        threshold = now - timedelta(minutes=20)
        required_slot = threshold.replace(
            minute=threshold.minute // 15 * 15, second=0, microsecond=0
        )
        if required_slot < threshold:
            required_slot += timedelta(minutes=15)
    evaluated = _timestamp(latest.get("scheduled_for")) if latest else None
    started = _timestamp(latest.get("started_at")) if latest else None
    interrupted = bool(
        latest and latest["status"] == "running" and started
        and now - started > timedelta(minutes=10)
    )
    if interrupted:
        schedule = "interrupted_unknown"
    elif latest is None:
        schedule = "unknown"
    elif evaluated is None:
        schedule = "unknown"
    elif evaluated < required_slot and (pipeline == "scores" or now > deadline):
        schedule = "overdue"
    elif latest["status"] == "failed":
        schedule = "failed"
    elif latest["status"] == "running":
        schedule = "running"
    elif evaluated < due:
        schedule = "within_grace"
    else:
        schedule = "healthy"

    fetched_at = _timestamp(
        (last_success.get("metrics") or {}).get("api_fetched_at")
        or last_success.get("finished_at") or last_success.get("started_at")
    ) if last_success else None
    if pipeline == "odds":
        fetched_target = _timestamp(last_success.get("target_timestamp")) if last_success else None
        fresh = fetched_target is not None and fetched_target >= target
        freshness = "fresh" if fresh else ("within_grace" if now <= fetch_deadline else "stale")
    else:
        freshness = "fresh" if fetched_at and now - fetched_at <= timedelta(minutes=cadence + 5) else "stale"
    if last_success is None:
        freshness = "unknown" if pipeline == "scores" or now > fetch_deadline else "within_grace"
    return {
        "schedule_health": schedule,
        "fetch_freshness": freshness,
        "current_target": target if pipeline == "odds" else None,
        "latest_due": due,
        "next_expected_tick": due + timedelta(minutes=1440 if pipeline == "odds" else 15),
        "evaluation_deadline": deadline,
        "required_evaluation": required_slot,
        "fetch_cadence_minutes": cadence,
        "fetch_grace_minutes": 5 if pipeline == "scores" else 15,
        "interrupted": interrupted,
    }


def _host(row, now: datetime) -> dict:
    if row is None:
        return {"state": "unknown", "observed_at": None, "timers": None, "services": None,
                "collection_error": None}
    observed_at, source, details = row
    details = details or {}
    result = {
        "observed_at": observed_at, "source": source,
        "state": "fresh" if now - _timestamp(observed_at) <= timedelta(minutes=5) else "stale",
    }
    for group, names, keys in (
        ("timers", ("odds", "scores"), ("enabled", "active", "last_trigger", "next_trigger")),
        ("services", ("odds", "scores", "proxy"), ("active_state", "result", "exec_status")),
    ):
        values = details.get(group) or {}
        result[group] = {
            name: {key: (values.get(name) or {}).get(key) for key in keys}
            for name in names
        }
    # Expose failure presence, not collector output or raw exceptions.
    error = details.get("collection_error") or details.get("error") or details.get("errors")
    result["collection_error"] = bool(error)
    if error:
        result["state"] = "collection_error"
    return result


class PipelineObservabilityRepository:
    def __init__(self, database: Database, *, cache_seconds: float = 15) -> None:
        self.database = database
        self.cache_seconds = cache_seconds
        self._cache: tuple[float, dict] | None = None
        self._lock = Lock()

    @contextmanager
    def _cursor(self):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '5s'")
                yield cursor
            finally:
                cursor.close()

    def get_run(self, run_id: str) -> dict | None:
        with self._cursor() as cursor:
            cursor.execute(
                f"SELECT {', '.join(RUN_COLUMNS)} FROM pipeline_ops.runs WHERE run_id = %s",
                (run_id,),
            )
            return _run(cursor.fetchone())

    def list_runs(
        self, *, pipeline: str | None, status: str | None,
        start_date: date | None, end_date: date | None, limit: int, offset: int,
    ) -> dict:
        clauses, params = [], []
        # Default browsing is bounded to the last 30 days; explicit dates can
        # retrieve older history without an unbounded result set.
        if start_date:
            start = datetime.combine(start_date, time.min, UTC)
        elif end_date:
            first_day = date.fromordinal(max(1, end_date.toordinal() - 30))
            start = datetime.combine(first_day, time.min, UTC)
        else:
            start = datetime.now(UTC) - timedelta(days=30)
        clauses.append("started_at >= %s")
        params.append(start)
        if end_date:
            clauses.append("started_at < %s")
            params.append(datetime.combine(end_date + timedelta(days=1), time.min, UTC))
        for column, value in (("pipeline", pipeline), ("status", status)):
            if value is not None:
                clauses.append(f"{column} = %s")
                params.append(value)
        params.extend((limit + 1, offset))
        with self._cursor() as cursor:
            cursor.execute(
                f"SELECT {', '.join(RUN_COLUMNS)} FROM pipeline_ops.runs "
                f"WHERE {' AND '.join(clauses)} "
                "ORDER BY started_at DESC, run_id DESC LIMIT %s OFFSET %s",
                tuple(params),
            )
            rows = cursor.fetchall()
        return {
            "items": [_run(row) for row in rows[:limit]], "limit": limit,
            "offset": offset, "has_more": len(rows) > limit,
        }

    def summary(self) -> dict:
        with self._lock:
            if self._cache and monotonic() - self._cache[0] < self.cache_seconds:
                return deepcopy(self._cache[1])
            result = self._summary(datetime.now(UTC))
            self._cache = (monotonic(), result)
            return deepcopy(result)

    def _summary(self, now: datetime) -> dict:
        with self._cursor() as cursor:
            cursor.execute(
                """SELECT
                   COUNT(*) FILTER (WHERE g.commence_time >= %s - INTERVAL '6 hours'
                       AND g.commence_time <= %s AND s.completed IS NOT TRUE),
                   COUNT(*) FILTER (WHERE g.commence_time < %s - INTERVAL '6 hours'
                       AND s.completed IS NOT TRUE),
                   COUNT(*) FILTER (WHERE g.commence_time > %s)
                   FROM game_tracker.games g
                   LEFT JOIN game_tracker.scores s USING (game_id)
                   WHERE g.sport_key = %s""",
                (now, now, now, now, "americanfootball_ncaaf"),
            )
            active, unresolved, future = cursor.fetchone()
            cursor.execute(
                """SELECT MAX(m.snapshot_timestamp)
                   FROM game_tracker.market_snapshots m
                   JOIN game_tracker.games g USING (game_id)
                   WHERE g.sport_key = %s""",
                ("americanfootball_ncaaf",),
            )
            snapshot = cursor.fetchone()[0]
            games = bookmakers = None
            if snapshot is not None:
                cursor.execute(
                    """SELECT COUNT(DISTINCT m.game_id), COUNT(DISTINCT m.bookmaker_key)
                       FROM game_tracker.market_snapshots m
                       JOIN game_tracker.games g USING (game_id)
                       WHERE m.snapshot_timestamp = %s AND g.sport_key = %s""",
                    (snapshot, "americanfootball_ncaaf"),
                )
                games, bookmakers = cursor.fetchone()
            pipelines = {}
            for pipeline in ("odds", "scores"):
                selected = {}
                predicates = {
                    "latest_attempt": "TRUE",
                    "last_evaluation": "trigger = 'scheduled'",
                    "last_successful_fetch": "metrics->>'api_fetched_at' IS NOT NULL",
                    "last_write": """status = 'succeeded' AND (
                        COALESCE((metrics->>'games_written')::bigint, 0) > 0 OR
                        COALESCE((metrics->>'snapshots_written')::bigint, 0) > 0 OR
                        COALESCE((metrics->>'scores_written')::bigint, 0) > 0)""",
                }
                for name, predicate in predicates.items():
                    cursor.execute(
                        f"SELECT {', '.join(RUN_COLUMNS)} FROM pipeline_ops.runs "
                        f"WHERE pipeline = %s AND ({predicate}) "
                        "ORDER BY started_at DESC, run_id DESC LIMIT 1", (pipeline,),
                    )
                    selected[name] = _run(cursor.fetchone())
                pipelines[pipeline] = {
                    **selected,
                    **pipeline_health(pipeline, now=now, latest=selected["last_evaluation"],
                                      last_success=selected["last_successful_fetch"], active_games=active),
                }
                attempt = selected["latest_attempt"]
                if attempt and attempt["status"] == "running" and (
                    now - _timestamp(attempt["started_at"]) > timedelta(minutes=10)
                ):
                    pipelines[pipeline]["interrupted"] = True
                    pipelines[pipeline]["schedule_health"] = "interrupted_unknown"
            cursor.execute(
                """SELECT metrics->>'quota_remaining', metrics->>'quota_used',
                   metrics->>'quota_last', metrics->>'quota_observed_at'
                   FROM pipeline_ops.runs
                   WHERE metrics->>'quota_observed_at' IS NOT NULL
                   ORDER BY (metrics->>'quota_observed_at')::timestamptz DESC LIMIT 1"""
            )
            quota_row = cursor.fetchone()
            quota = dict(zip(
                ("remaining", "used", "last", "observed_at"),
                quota_row if quota_row else (None,) * 4,
            ))
            cursor.execute(
                """SELECT observed_at, source, details FROM pipeline_ops.host_observations
                   ORDER BY observed_at DESC, observation_id DESC LIMIT 1"""
            )
            host = _host(cursor.fetchone(), now)
        return {
            "generated_at": now, "cache_seconds": self.cache_seconds, "pipelines": pipelines,
            "coverage": {"latest_snapshot": snapshot, "games_at_snapshot": games,
                         "bookmakers_at_snapshot": bookmakers, "active_games": active,
                         "unresolved_older_than_6h": unresolved, "future_games": future},
            "quota": quota, "host": host,
        }
