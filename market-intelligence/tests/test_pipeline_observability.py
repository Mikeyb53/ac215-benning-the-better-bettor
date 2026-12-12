from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from market_intelligence.api import create_app
from market_intelligence.services.core.pipeline_observability import (
    PipelineObservabilityRepository, RUN_COLUMNS, _host, _run, pipeline_health,
)
import test_api as api_fixtures

UTC = timezone.utc
NOW = datetime(2026, 10, 16, 12, 31, tzinfo=UTC)


class FakePipelines:
    def __init__(self):
        self.calls = []
        self.error = False

    def summary(self):
        self.calls.append("summary")
        if self.error:
            raise RuntimeError("postgresql://user:secret@host private SQL error")
        return {
            "generated_at": NOW, "cache_seconds": 15, "pipelines": {},
            "coverage": {
                "latest_snapshot": None, "games_at_snapshot": None, "bookmakers_at_snapshot": None,
                "active_games": 0, "unresolved_older_than_6h": 0, "future_games": 0,
            },
            "quota": {"remaining": None, "used": None, "last": None, "observed_at": None},
            "host": _host(None, NOW),
        }

    def list_runs(self, **filters):
        self.calls.append(filters)
        if self.error:
            raise RuntimeError("secret database password")
        return {"items": [], "limit": filters["limit"], "offset": filters["offset"], "has_more": False}

    def get_run(self, run_id):
        self.calls.append(run_id)
        if self.error:
            raise RuntimeError("secret database password")
        return None


@pytest.fixture
def client():
    store = FakePipelines()
    app = create_app(
        settings=api_fixtures.make_settings(), repository=api_fixtures.FakeRepository(),
        pipeline_repository=store, token_verifier=api_fixtures.SubmissionApiTests.verify_token,
    )
    return TestClient(app), store


@pytest.mark.parametrize("path", ["summary", "runs", f"runs/{uuid4()}"])
@pytest.mark.parametrize("token,code", [(None, 401), ("invalid", 401), ("not-allowlisted", 403)])
def test_pipeline_routes_require_allowlisted_user(client, path, token, code):
    http, store = client
    response = http.get("/api/v1/pipelines/" + path,
                        headers={"Authorization": f"Bearer {token}"} if token else {})
    assert response.status_code == code
    assert response.headers["cache-control"] == "no-store"
    assert not store.calls


AUTH = {"Authorization": "Bearer valid"}


def test_summary_and_filters_use_injected_repository(client):
    http, store = client
    assert http.get("/api/v1/pipelines/summary", headers=AUTH).status_code == 200
    response = http.get(
        "/api/v1/pipelines/runs?pipeline=scores&status=skipped&start_date=2026-01-01"
        "&end_date=2026-01-31&limit=10&offset=20", headers=AUTH,
    )
    assert response.status_code == 200
    assert store.calls[-1] == {
        "pipeline": "scores", "status": "skipped", "start_date": date(2026, 1, 1),
        "end_date": date(2026, 1, 31), "limit": 10, "offset": 20,
    }


@pytest.mark.parametrize("query", [
    "pipeline=bad", "status=bad", "limit=101", "limit=0", "offset=-1",
    "offset=10001", "start_date=bad", "end_date=9999-12-31",
    "start_date=2026-02-01&end_date=2026-01-01",
])
def test_invalid_filters_do_not_query_database(client, query):
    http, store = client
    assert http.get("/api/v1/pipelines/runs?" + query, headers=AUTH).status_code == 422
    assert not store.calls


def test_run_uuid_and_not_found(client):
    http, store = client
    assert http.get("/api/v1/pipelines/runs/not-a-uuid", headers=AUTH).status_code == 422
    assert not store.calls
    run_id = str(uuid4())
    assert http.get("/api/v1/pipelines/runs/" + run_id, headers=AUTH).status_code == 404
    assert store.calls == [run_id]
    store.get_run = lambda value: {**run(status="skipped"), "run_id": value}
    assert http.get("/api/v1/pipelines/runs/" + run_id, headers=AUTH).json()["run_id"] == run_id


@pytest.mark.parametrize("path", ["summary", "runs", f"runs/{uuid4()}"])
def test_database_errors_are_safe_503(client, path, caplog):
    http, store = client
    store.error = True
    response = http.get("/api/v1/pipelines/" + path, headers=AUTH)
    assert response.status_code == 503
    assert "secret" not in response.text + caplog.text
    assert "postgresql" not in response.text + caplog.text


def test_invalid_monitoring_response_is_a_safe_503(client, caplog):
    http, store = client
    store.summary = lambda: {"private_error": "not-for-the-browser"}
    response = http.get("/api/v1/pipelines/summary", headers=AUTH)
    assert response.status_code == 503
    assert "not-for-the-browser" not in response.text + caplog.text


def test_openapi_declares_monitoring_response_contracts(client):
    http, _ = client
    paths = http.get("/openapi.json").json()["paths"]
    assert paths["/api/v1/pipelines/summary"]["get"]["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/PipelineSummaryResponse"
    }


def run(*, started=NOW, status="succeeded", scheduled=None, target=None, metrics=None):
    return {
        "run_id": str(uuid4()), "pipeline": "odds", "started_at": started,
        "finished_at": started if status != "running" else None,
        "scheduled_for": scheduled or started, "status": status,
        "target_timestamp": target, "metrics": metrics or {}, "trigger": "scheduled",
    }


def test_odds_skip_does_not_make_fetch_fresh():
    latest = run(status="skipped", scheduled=NOW.replace(hour=12, minute=15))
    old = run(started=NOW - timedelta(days=1), target=NOW.replace(hour=12, minute=0) - timedelta(days=1))
    result = pipeline_health("odds", now=NOW, latest=latest, last_success=old, active_games=0)
    assert result["schedule_health"] == "healthy"
    assert result["fetch_freshness"] == "stale"
    assert result["current_target"] == NOW.replace(hour=12, minute=0)


def test_odds_due_and_grace_boundaries():
    previous = run(started=NOW - timedelta(days=1), scheduled=NOW.replace(minute=15) - timedelta(days=1))
    for minute, schedule in [(14, "healthy"), (15, "within_grace"), (30, "within_grace"), (31, "overdue")]:
        result = pipeline_health("odds", now=NOW.replace(minute=minute), latest=previous, last_success=None, active_games=0)
        assert result["schedule_health"] == schedule
    assert pipeline_health("odds", now=NOW.replace(hour=11), latest=None, last_success=None, active_games=0)["current_target"].day == 15


def test_fetch_freshness_is_independent_of_failure_and_interrupted_run():
    success = run(started=NOW - timedelta(minutes=2), target=NOW.replace(minute=0))
    interrupted = run(started=NOW - timedelta(minutes=11), status="running")
    result = pipeline_health("odds", now=NOW, latest=interrupted, last_success=success, active_games=0)
    assert result["schedule_health"] == "interrupted_unknown"
    assert result["fetch_freshness"] == "fresh"
    failed = run(status="failed")
    assert pipeline_health("odds", now=NOW, latest=failed, last_success=success, active_games=0)["schedule_health"] == "failed"


@pytest.mark.parametrize("active,age,expected", [(1, 20, "fresh"), (1, 21, "stale"), (0, 65, "fresh"), (0, 66, "stale")])
def test_scores_active_idle_fetch_cadence(active, age, expected):
    fetched = NOW - timedelta(minutes=age)
    success = run(metrics={"api_fetched_at": fetched.isoformat()})
    result = pipeline_health("scores", now=NOW, latest=run(status="skipped"), last_success=success, active_games=active)
    assert result["fetch_freshness"] == expected


def test_scores_evaluation_grace_and_unknowns():
    latest = run(started=NOW.replace(minute=0), scheduled=NOW.replace(minute=0), status="skipped")
    assert pipeline_health("scores", now=NOW.replace(minute=20), latest=latest, last_success=None, active_games=0)["schedule_health"] == "within_grace"
    assert pipeline_health("scores", now=NOW.replace(minute=21), latest=latest, last_success=None, active_games=0)["schedule_health"] == "overdue"
    unknown = pipeline_health("scores", now=NOW, latest=None, last_success=None, active_games=0)
    assert unknown["schedule_health"] == unknown["fetch_freshness"] == "unknown"


@pytest.mark.parametrize("minute,second,expected", [
    (20, 0, "within_grace"), (20, 1, "overdue"),
    (30, 0, "overdue"), (35, 0, "overdue"), (0, 0, "healthy"),
])
def test_score_tick_grace_does_not_restart_on_next_quarter_hour(minute, second, expected):
    now = NOW.replace(minute=minute, second=second)
    latest = run(scheduled=now.replace(minute=0, second=0), status="skipped")
    result = pipeline_health("scores", now=now, latest=latest, last_success=None, active_games=0)
    assert result["schedule_health"] == expected
    assert result["next_expected_tick"] > now



def test_host_strings_unknown_and_collection_error():
    assert _host(None, NOW)["state"] == "unknown"
    details = {"timers": {"odds": {"enabled": "enabled", "active": "inactive"}},
               "services": {"proxy": {"exec_status": "0"}}, "collection_error": "secret raw error"}
    result = _host((NOW, "systemd", details), NOW)
    assert result["timers"]["odds"]["enabled"] == "enabled"
    assert result["services"]["proxy"]["exec_status"] == "0"
    assert result["timers"]["scores"]["active"] is None
    assert result["collection_error"] is True
    assert "secret" not in str(result)
    assert _host((NOW - timedelta(minutes=6), "systemd", {}), NOW)["state"] == "stale"


class FakeCursor:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.queries = []
        self.closed = False

    def execute(self, query, params=None):
        self.queries.append((" ".join(query.split()), params))

    def fetchone(self):
        return next(self.rows)

    def fetchall(self):
        return next(self.rows)

    def close(self):
        self.closed = True


class FakeDatabase:
    def __init__(self, rows):
        self.cursor_value = FakeCursor(rows)
        self.connections = 0

    @contextmanager
    def connection(self):
        self.connections += 1
        yield self

    def cursor(self):
        return self.cursor_value


def row(value):
    return tuple(value.get(key) for key in RUN_COLUMNS)


def test_repository_parameterized_pagination_and_projection():
    rows = [row(run()), row(run()), row(run())]
    database = FakeDatabase([rows])
    store = PipelineObservabilityRepository(database)
    result = store.list_runs(pipeline="scores", status="skipped", start_date=date(2026, 1, 1),
                             end_date=date(2026, 1, 31), limit=2, offset=10)
    assert len(result["items"]) == 2 and result["has_more"]
    query, params = database.cursor_value.queries[-1]
    assert "pipeline = %s" in query and "LIMIT %s OFFSET %s" in query
    assert params[-4:] == ("scores", "skipped", 3, 10)
    assert params[1] == datetime(2026, 2, 1, tzinfo=UTC)
    assert database.cursor_value.queries[0][0] == "SET TRANSACTION READ ONLY"
    assert "statement_timeout" in database.cursor_value.queries[1][0]
    assert database.cursor_value.closed
    value = run(metrics={"records_received": 0, "password": "secret"})
    value["error_category"] = "Error: secret password"
    sanitized = _run(row(value))
    assert sanitized["metrics"] == {"records_received": 0}
    assert sanitized["error_category"] == "UnknownError"


def test_summary_queries_coverage_telemetry_and_short_cache():
    success = run(target=NOW.replace(minute=0), metrics={"games_written": 0, "snapshots_written": 2})
    skipped = run(status="skipped")
    # coverage, latest snapshot, counts, four telemetry reads per pipeline,
    # globally shared quota, and no host collector installed.
    database = FakeDatabase([
        (2, 8, 5), (NOW,), (12, 6),
        row(skipped), row(skipped), row(success), row(success),
        row(skipped), row(skipped), row(success), None,
        ("0", "42", None, NOW.isoformat()), None,
    ])
    store = PipelineObservabilityRepository(database)
    result = store.summary()
    assert result["coverage"] == {
        "latest_snapshot": NOW, "games_at_snapshot": 12, "bookmakers_at_snapshot": 6,
        "active_games": 2, "unresolved_older_than_6h": 8, "future_games": 5,
    }
    assert result["quota"]["remaining"] == "0"
    assert result["quota"]["last"] is None
    assert result["host"]["state"] == "unknown"
    assert result["pipelines"]["scores"]["last_write"] is None
    queries = [query for query, _ in database.cursor_value.queries]
    assert any("s.completed IS NOT TRUE" in query and "6 hours" in query for query in queries)
    assert any("metrics->>'snapshots_written'" in query and "status = 'succeeded'" in query for query in queries)
    assert any("quota_observed_at" in query and "ORDER BY" in query for query in queries)
    assert any("g.sport_key = %s" in query for query in queries)
    assert any("metrics->>'api_fetched_at' IS NOT NULL" in query for query in queries)
    result["host"]["state"] = "modified"
    assert store.summary()["host"]["state"] == "unknown"
    assert database.connections == 1


def test_summary_no_snapshot_or_quota_means_unknown_not_zero():
    database = FakeDatabase([(0, 0, 4), (None,), *([None] * 8), None, None])
    result = PipelineObservabilityRepository(database).summary()
    assert result["coverage"]["games_at_snapshot"] is None
    assert all(value is None for value in result["quota"].values())
    assert result["pipelines"]["odds"]["last_successful_fetch"] is None


def test_earliest_end_date_is_valid_and_bounded():
    database = FakeDatabase([[]])
    PipelineObservabilityRepository(database).list_runs(
        pipeline=None, status=None, start_date=None, end_date=date.min, limit=25, offset=0,
    )
    _, params = database.cursor_value.queries[-1]
    assert params[0] == datetime(1, 1, 1, tzinfo=UTC)
