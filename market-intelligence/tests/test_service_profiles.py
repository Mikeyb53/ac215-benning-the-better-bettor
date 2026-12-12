from dataclasses import replace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from market_intelligence.api import ServiceProfile, create_app
from test_api import FakeRepository, FakeTaskEnqueuer, make_settings
from test_subscriber_tools import Accounts, Games, Plans


def routes(app):
    return {
        (method, path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }


def make_service(profile, **kwargs):
    return create_app(service=profile, settings=make_settings(), **kwargs)


def test_split_route_sets_exactly_cover_monolith_without_business_overlap():
    shared = {("get", "/health"), ("get", "/api/v1/config")}
    monolith_app = make_service("monolith")
    monolith = routes(monolith_app) - shared
    profiles = [
        routes(make_service(profile)) - shared
        for profile in ("core", "gametime", "gameplan", "gamehut")
    ]
    assert set.union(*profiles) == monolith
    for index, owned in enumerate(profiles):
        for other in profiles[index + 1:]:
            assert owned.isdisjoint(other)
    core, gametime, gameplan, gamehut = profiles
    assert ("post", "/tasks/game-replay/tick") in core
    assert ("post", "/tasks/process") in core
    assert ("get", "/api/v1/subscribers/me") in core
    assert ("get", "/api/v1/subscribers/gameday/games") in gametime
    assert ("post", "/api/v1/subscribers/gameplan/plans") in gameplan
    assert ("get", "/api/v1/subscribers/gameplan/plans") in gamehut
    assert ("get", "/api/v1/subscribers/gameplan/plans/{plan_id}/results") in gamehut


@pytest.mark.parametrize("profile", ["core", "gametime", "gameplan", "gamehut"])
def test_owned_openapi_operations_preserve_monolith_contract(profile):
    original = make_service("monolith").openapi()["paths"]
    split = make_service(profile).openapi()["paths"]
    for path, operations in split.items():
        for method, operation in operations.items():
            assert operation == original[path][method]


@pytest.mark.parametrize("profile", ["gametime", "gameplan", "gamehut"])
def test_interactive_lifespan_needs_no_ai_or_queue_configuration(profile, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Interactive startup must not initialize core cloud clients")

    for name in ("Database", "CloudTaskQueue", "ContentStorage", "RagEngine", "create_gemini_client"):
        monkeypatch.setattr(f"market_intelligence.api.{name}", forbidden)
    settings = replace(
        make_settings(), project_id="", region="", gemini_model="",
        rag_corpus_resource_name="", content_bucket="", tasks_location=None,
        tasks_queue=None, task_target_url=None, task_oidc_audience=None,
        task_service_account=None,
    )
    with TestClient(create_app(service=profile, settings=settings)) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/health").headers["x-mi-service"] == profile
        assert client.get("/api/v1/config").json() == {"oauth_client_id": "test-client"}
        assert client.app.state.processor is None
        assert client.app.state.task_enqueuer is None
        assert client.app.state.repository is None
        assert client.post("/tasks/process", json={"document_id": "test"}).status_code == 404


def test_invalid_profile_and_missing_configuration_fail_explicitly():
    with pytest.raises(ValueError):
        make_service("gameplna")
    settings = replace(make_settings(), oauth_client_id="", database_url=None)
    with pytest.raises(RuntimeError, match="OAUTH_CLIENT_ID.*CLOUD_SQL_INSTANCE.*DATABASE_USER"):
        with TestClient(create_app(service="gametime", settings=settings)):
            pass


def test_core_still_initializes_and_does_not_expose_split_routes():
    queue = FakeTaskEnqueuer()
    with TestClient(make_service("core", repository=FakeRepository(), task_enqueuer=queue)) as client:
        assert client.app.state.task_enqueuer is queue
        assert client.get("/health").status_code == 200
        for path in ("/api/v1/gameday/games", "/api/v1/gameplan/plans"):
            assert client.get(path).status_code == 404


def test_subscriber_auth_ownership_and_plan_flow_survive_separate_apps():
    import time

    accounts, plans, games = Accounts(), Plans(), Games()

    def verify(token, audience):
        assert audience == "test-client"
        return {
            "sub": token, "email": f"{token}@example.com",
            "email_verified": True, "exp": int(time.time()) + 3600,
        }

    def client(profile):
        return TestClient(make_service(
            profile, subscriber_repository=accounts, gameplan_repository=plans,
            gameday_repository=games, token_verifier=verify,
        ))

    one = {"Authorization": "Bearer one"}
    two = {"Authorization": "Bearer two"}
    prefix = "/api/v1/subscribers/gameplan"
    with client("gametime") as gametime, client("gameplan") as gameplan, client("gamehut") as gamehut:
        assert gametime.get("/api/v1/subscribers/gameday/games").status_code == 401
        upcoming = gametime.get("/api/v1/subscribers/gameday/games", headers=one)
        assert upcoming.status_code == 200
        assert upcoming.headers["cache-control"] == "no-store"
        history = gametime.get("/api/v1/subscribers/gameday/games/game-1/odds-history", headers=one)
        assert history.status_code == 200
        assert gameplan.post(prefix + "/preview", json={}).status_code == 401
        preview = gameplan.post(prefix + "/preview", headers=one, json={})
        assert preview.status_code == 200
        assert preview.headers["cache-control"] == "no-store"
        saved = gameplan.post(prefix + "/plans", headers=one, json={
            "preview_id": preview.json()["preview_id"], "row_keys": ["row"],
            "name": "Split service paper plan", "idempotency_key": "abcdefgh",
        })
        assert saved.status_code == 201
        plan_id = saved.json()["plan_id"]
        assert gamehut.get(prefix + "/plans").status_code == 401
        assert len(gamehut.get(prefix + "/plans", headers=one).json()["items"]) == 1
        assert gamehut.get(prefix + "/plans", headers=two).json()["items"] == []
        for suffix in ("", "/results"):
            path = prefix + f"/plans/{plan_id}" + suffix
            result = gamehut.get(path, headers=one)
            assert result.status_code == 200
            assert result.headers["cache-control"] == "no-store"
            assert gamehut.get(path, headers=two).status_code == 404
        assert gamehut.get(prefix + "/plans/not-uuid/results", headers=one).status_code == 422
        assert gamehut.post(prefix + "/preview", json={}, headers=one).status_code == 404
        assert gameplan.get(prefix + "/plans", headers=one).status_code == 405
        assert gametime.get("/api/v1/gameday/games", headers=one).status_code == 403
        assert gameplan.get("/api/v1/signals", headers=one).status_code == 404
        accounts.active = False
        assert gametime.get("/api/v1/subscribers/gameday/games", headers=one).status_code == 403
        assert gameplan.post(prefix + "/preview", json={}, headers=one).status_code == 403
        assert gamehut.get(prefix + "/plans", headers=one).status_code == 403


@pytest.mark.parametrize("profile", ["gametime", "gameplan", "gamehut"])
def test_readiness_checks_database_and_shutdown_closes_connector(profile, monkeypatch):
    database = MagicMock()
    monkeypatch.setattr("market_intelligence.api.Database", lambda settings: database)
    with TestClient(make_service(profile)) as client:
        assert client.get("/ready").json() == {"status": "ready"}
        connection = database.connection.return_value.__enter__.return_value
        connection.cursor.return_value.execute.assert_called_once_with("SELECT 1")
        connection.rollback.assert_called_once()
        database.connection.side_effect = RuntimeError("private connection details")
        response = client.get("/ready")
        assert response.status_code == 503
        assert "private connection" not in response.text
        assert client.get("/health").status_code == 200
    database.close.assert_called_once()


def test_gametime_readiness_checks_separate_read_identity(monkeypatch):
    primary, read = MagicMock(), MagicMock()
    monkeypatch.setattr("market_intelligence.api.Database", lambda settings: (
        read if settings.database_user == "readonly-user" else primary
    ))
    settings = replace(make_settings(), gameday_database_user="readonly-user")
    with TestClient(create_app(service=ServiceProfile.GAMETIME, settings=settings)) as client:
        assert client.get("/ready").status_code == 200
        assert primary.connection.call_count == read.connection.call_count == 1
    primary.close.assert_called_once()
    read.close.assert_called_once()


@pytest.mark.parametrize("profile,path,method", [
    ("gametime", "/api/v1/subscribers/gameday/games", "get"),
    ("gameplan", "/api/v1/subscribers/gameplan/preview", "post"),
    ("gamehut", "/api/v1/subscribers/gameplan/plans", "get"),
])
def test_auth_database_failure_is_sanitized_for_every_service(profile, path, method):
    import time

    accounts = MagicMock()
    accounts.login.side_effect = RuntimeError("private DSN")
    app = make_service(profile, subscriber_repository=accounts, token_verifier=lambda *_: {
        "sub": str(uuid4()), "email": "subscriber@example.com", "email_verified": True,
        "exp": int(time.time()) + 3600,
    })
    with TestClient(app) as client:
        response = client.request(method, path, headers={"Authorization": "Bearer test"})
        assert response.status_code == 503
        assert "private DSN" not in response.text
