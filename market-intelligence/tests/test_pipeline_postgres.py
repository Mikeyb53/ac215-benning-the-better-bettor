"""Opt-in monitoring API checks against a disposable, pre-migrated PostgreSQL DB."""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import psycopg2
import pytest

from market_intelligence.api import create_app
from market_intelligence.services.core.pipeline_observability import PipelineObservabilityRepository
import test_api as api_fixtures


class ReaderDatabase:
    def __init__(self, url):
        self.url = url

    @contextmanager
    def connection(self):
        with closing(psycopg2.connect(self.url, options="-c role=pipeline_ops_reader")) as connection:
            yield connection


@contextmanager
def seeded_database(url):
    prefix = uuid4().hex
    now = datetime.now(timezone.utc)
    game_ids = [uuid4().hex for _ in range(4)]
    run_ids = [str(uuid4()) for _ in range(2)]
    bookmaker = f"fixture_{prefix}"
    other_sport = f"fixture_{prefix}"
    try:
        with closing(psycopg2.connect(url)) as connection:
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "INSERT INTO game_tracker.sports (sport_key) VALUES (%s), (%s) "
                        "ON CONFLICT DO NOTHING",
                        ("americanfootball_ncaaf", other_sport),
                    )
                    cursor.execute(
                        "INSERT INTO game_tracker.bookmakers (bookmaker_key) VALUES (%s)", (bookmaker,),
                    )
                    for game_id, sport, kickoff in zip(
                        game_ids,
                        ["americanfootball_ncaaf"] * 3 + [other_sport],
                        [now - timedelta(hours=1), now - timedelta(hours=8),
                         now + timedelta(days=60), now - timedelta(hours=1)],
                    ):
                        cursor.execute(
                            "INSERT INTO game_tracker.games "
                            "(game_id, sport_key, home_team, away_team, commence_time) "
                            "VALUES (%s,%s,'Fixture home','Fixture away',%s)", (game_id, sport, kickoff),
                        )
                    cursor.execute(
                        "INSERT INTO game_tracker.market_snapshots "
                        "(game_id, bookmaker_key, snapshot_timestamp) VALUES (%s,%s,%s),(%s,%s,%s)",
                        (game_ids[2], bookmaker, now, game_ids[3], bookmaker, now + timedelta(hours=1)),
                    )
                    for run_id, pipeline, status, metrics in (
                        (run_ids[0], "odds", "failed", {
                            "api_fetched_at": now.isoformat(), "records_received": 1,
                            "quota_observed_at": now.isoformat(), "quota_remaining": 0,
                            "private_field": "not-for-the-browser",
                        }),
                        (run_ids[1], "scores", "skipped", {"polling_mode": "idle"}),
                    ):
                        cursor.execute(
                            "INSERT INTO pipeline_ops.runs "
                            "(run_id,pipeline,scheduled_for,target_timestamp,trigger,started_at,"
                            "finished_at,status,metrics,skip_reason) "
                            "VALUES (%s,%s,%s,%s,'scheduled',%s,%s,%s,%s::jsonb,%s)",
                            (run_id, pipeline, now, now.replace(hour=12, minute=0, second=0, microsecond=0),
                             now, now, status, json.dumps(metrics),
                             "no_active_games" if status == "skipped" else None),
                        )
        yield PipelineObservabilityRepository(ReaderDatabase(url), cache_seconds=0), run_ids
    finally:
        with closing(psycopg2.connect(url)) as connection:
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute("DELETE FROM pipeline_ops.runs WHERE run_id = ANY(%s::uuid[])", (run_ids,))
                    cursor.execute("DELETE FROM game_tracker.market_snapshots WHERE bookmaker_key=%s", (bookmaker,))
                    cursor.execute("DELETE FROM game_tracker.games WHERE game_id = ANY(%s)", (game_ids,))
                    cursor.execute("DELETE FROM game_tracker.bookmakers WHERE bookmaker_key=%s", (bookmaker,))
                    cursor.execute("DELETE FROM game_tracker.sports WHERE sport_key=%s", (other_sport,))


@pytest.fixture
def postgres_store():
    url = os.getenv("PIPELINE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires disposable PostgreSQL via PIPELINE_TEST_DATABASE_URL")
    with seeded_database(url) as values:
        yield values


def test_monitoring_reads_real_postgres_with_reader_role(postgres_store):
    store, run_ids = postgres_store
    summary = store.summary()
    assert summary["coverage"]["active_games"] == 1
    assert summary["coverage"]["unresolved_older_than_6h"] == 1
    assert summary["coverage"]["future_games"] == 1
    assert summary["coverage"]["games_at_snapshot"] == 1
    assert summary["pipelines"]["odds"]["last_successful_fetch"]["run_id"] == run_ids[0]
    assert summary["pipelines"]["odds"]["last_write"] is None
    assert summary["quota"]["remaining"] == "0"
    assert "private_field" not in str(summary)
    page = store.list_runs(
        pipeline="scores", status="skipped", start_date=None, end_date=None, limit=1, offset=0,
    )
    assert page["items"][0]["run_id"] == run_ids[1]
    assert store.get_run(run_ids[1])["metrics"]["polling_mode"] == "idle"
    with store.database.connection() as connection:
        with connection.cursor() as cursor:
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cursor.execute("DELETE FROM pipeline_ops.runs WHERE false")


def test_authenticated_api_reads_seeded_history(postgres_store):
    store, run_ids = postgres_store
    app = create_app(
        settings=api_fixtures.make_settings(), repository=api_fixtures.FakeRepository(),
        pipeline_repository=store, token_verifier=api_fixtures.SubmissionApiTests.verify_token,
    )
    http = TestClient(app)
    assert http.get("/api/v1/pipelines/summary").status_code == 401
    headers = {"Authorization": "Bearer valid"}
    summary = http.get("/api/v1/pipelines/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.headers["cache-control"] == "no-store"
    page = http.get("/api/v1/pipelines/runs?pipeline=scores&status=skipped", headers=headers)
    assert page.status_code == 200
    assert page.json()["items"][0]["run_id"] == run_ids[1]
    detail = http.get(f"/api/v1/pipelines/runs/{run_ids[0]}", headers=headers)
    assert detail.status_code == 200
    assert "private_field" not in detail.text
    assert detail.json()["metrics"]["quota_remaining"] == 0
