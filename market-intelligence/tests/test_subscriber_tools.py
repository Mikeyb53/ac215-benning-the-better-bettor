import time
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient

from market_intelligence.api import create_app
from test_api import FakeRepository, make_settings


class Accounts:
    active = True

    def login(self, principal):
        if not self.active or principal.email == "unapproved@example.com":
            return None
        return {"subscriber_id": principal.subject}


class Plans:
    def __init__(self):
        self.owners = []
        self.saved = {}

    def preview(self, body, creator):
        self.owners.append(creator)
        return {"preview_id": str(uuid4()), "created_by": creator}

    def save(self, body, creator):
        plan = {"plan_id": str(uuid4()), "created_by": creator}
        self.saved[plan["plan_id"]] = plan
        return plan

    def plans(self, creator, limit, offset, **kwargs):
        return {"items": [p for p in self.saved.values() if p["created_by"] == creator]}

    def detail(self, plan_id, creator, **kwargs):
        plan = self.saved.get(str(plan_id))
        if not plan or plan["created_by"] != creator:
            raise HTTPException(404, "Plan not found.")
        return plan


class Games:
    def list_upcoming(self, **kwargs):
        return [{"game_id": "game-1"}]

    def quote_history(self, game_id, *, as_of, now, limit, offset):
        if game_id != "game-1":
            return None
        assert as_of <= now
        return [
            {"snapshot_id": i, "bookmaker_key": "book", "snapshot_timestamp": as_of}
            for i in range(offset, min(offset + limit, 3))
        ]


def setup():
    accounts, plans = Accounts(), Plans()

    def verify(token, _audience):
        return {
            "sub": token, "email": f"{token}@example.com",
            "email_verified": True, "exp": int(time.time()) + 3600,
        }

    app = create_app(
        settings=make_settings(), repository=FakeRepository(), token_verifier=verify,
        subscriber_repository=accounts, gameplan_repository=plans, gameday_repository=Games(),
    )
    return TestClient(app), accounts, plans


def test_tools_require_active_subscriber_and_do_not_unlock_staff():
    client, accounts, _ = setup()
    path = "/api/v1/subscribers/gameday/games"
    assert client.get(path).status_code == 401
    headers = {"Authorization": "Bearer one"}
    response = client.get(path, headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/api/v1/gameday/games", headers=headers).status_code == 403
    assert client.get("/api/v1/signals", headers=headers).status_code == 403
    accounts.active = False
    assert client.get(path, headers=headers).status_code == 403
    assert client.post("/api/v1/subscribers/gameplan/preview", headers=headers, json={}).status_code == 403


def test_gameday_pagination_uses_same_snapshot_across_pages():
    client, _, _ = setup()
    calls = []

    class PagedGames:
        def list_upcoming(self, *, as_of, limit, offset):
            calls.append((as_of, limit, offset))
            return [{"game_id": str(i)} for i in range(offset, min(offset + limit, 205))]

    client.app.state.gameday_repository = PagedGames()
    headers = {"Authorization": "Bearer one"}
    first = client.get("/api/v1/subscribers/gameday/games?limit=100", headers=headers).json()
    assert len(first["items"]) == 100
    assert first["next_offset"] == 100
    second = client.get("/api/v1/subscribers/gameday/games", params={
        "limit": 100, "offset": first["next_offset"], "as_of": first["as_of"],
    }, headers=headers).json()
    assert second["next_offset"] == 200
    last = client.get("/api/v1/subscribers/gameday/games", params={
        "limit": 100, "offset": second["next_offset"], "as_of": first["as_of"],
    }, headers=headers).json()
    assert [item["game_id"] for item in last["items"]] == ["200", "201", "202", "203", "204"]
    assert last["next_offset"] is None
    assert all(call[0] == calls[0][0] and call[1] == 101 for call in calls)
    assert [call[2] for call in calls] == [0, 100, 200]


def test_plan_owner_is_stable_subscriber_namespace_and_cross_owner_is_denied():
    client, _, plans = setup()
    prefix = "/api/v1/subscribers/gameplan"
    one, two = {"Authorization": "Bearer one"}, {"Authorization": "Bearer two"}
    response = client.post(prefix + "/preview", headers=one, json={})
    assert response.status_code == 200
    assert plans.owners == ["subscriber:one"]
    plan = client.post(prefix + "/plans", headers=one, json={
        "preview_id": response.json()["preview_id"], "row_keys": ["row"],
        "name": "My paper plan", "idempotency_key": "abcdefgh",
    })
    assert plan.status_code == 201
    plan_id = plan.json()["plan_id"]
    assert client.get(prefix + "/plans", headers=two).json()["items"] == []
    for suffix in ("", "/results"):
        assert client.get(prefix + f"/plans/{plan_id}" + suffix, headers=one).status_code == 200
        assert client.get(prefix + f"/plans/{plan_id}" + suffix, headers=two).status_code == 404
    assert client.get(prefix + "/plans/not-uuid/results", headers=one).status_code == 422


def test_subscriber_team_filter_uses_subscriber_owner():
    client, _, plans = setup()
    seen = []
    def list_plans(creator, limit, offset, **kwargs):
        seen.append((creator, limit, offset, kwargs["team"]))
        return {"items": [], "total": 0}
    plans.plans = list_plans
    response = client.get("/api/v1/subscribers/gameplan/plans?team=Home&limit=10",
                          headers={"Authorization": "Bearer one"})
    assert response.status_code == 200
    assert seen == [("subscriber:one", 10, 0, "Home")]


def test_subscriber_save_accepts_explicit_sides():
    client, _, plans = setup()
    captured = []
    original = plans.save

    def save(body, creator):
        captured.append((body, creator))
        return original(body, creator)

    plans.save = save
    response = client.post("/api/v1/subscribers/gameplan/plans",
                           headers={"Authorization": "Bearer one"},
                           json={"preview_id": str(uuid4()), "selections": [
                               {"row_key": "snapshot:moneyline", "side": "away"},
                               {"row_key": "snapshot:moneyline", "side": "home"},
                           ], "name": "Paper", "idempotency_key": "abcdefgh"})
    assert response.status_code == 201
    assert captured[0][1] == "subscriber:one"
    assert [(item.row_key, item.side) for item in captured[0][0].selections] == [
        ("snapshot:moneyline", "away"), ("snapshot:moneyline", "home")
    ]


def test_authorization_database_error_is_explicit_and_sanitized():
    client, accounts, _ = setup()

    def broken(_principal):
        raise RuntimeError("private connection details")

    accounts.login = broken
    response = client.get("/api/v1/subscribers/gameday/games", headers={"Authorization": "Bearer one"})
    assert response.status_code == 503
    assert "private connection" not in response.text


def test_history_requires_active_subscriber_and_uses_bounded_snapshot_paging():
    client, accounts, _ = setup()
    path = "/api/v1/subscribers/gameday/games/game-1/odds-history"
    headers = {"Authorization": "Bearer one"}
    assert client.get(path).status_code == 401
    first = client.get(path + "?limit=2", headers=headers)
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    payload = first.json()
    assert len(payload["items"]) == 2
    assert payload["next_offset"] == 2
    assert payload["truncated"] is False
    second = client.get(path, params={"limit": 2, "offset": 2, "as_of": payload["as_of"]}, headers=headers)
    assert len(second.json()["items"]) == 1
    assert second.json()["next_offset"] is None
    assert client.get(path + "?limit=501", headers=headers).status_code == 422
    assert client.get(path, params={"as_of": "2999-01-01T00:00:00Z"}, headers=headers).status_code == 422
    assert client.get(path, params={"as_of": "2026-01-01T00:00:00"}, headers=headers).status_code == 422
    assert client.get(path.replace("game-1", "missing"), headers=headers).status_code == 404
    accounts.active = False
    assert client.get(path, headers=headers).status_code == 403
