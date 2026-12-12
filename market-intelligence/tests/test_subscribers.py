import time

from fastapi.testclient import TestClient

from market_intelligence.api import create_app
from test_api import FakeProcessor, FakeRepository, FakeTaskEnqueuer, make_settings


class Store:
    def __init__(self):
        self.approved = {"approved@example.com"}
        self.accounts = {}
        self.calls = 0

    def signup(self, principal):
        self.calls += 1
        if principal.email not in self.approved:
            return None
        return self.accounts.setdefault(principal.subject, {"subscriber_id": "account-1"})

    def login(self, principal):
        self.calls += 1
        return self.accounts.get(principal.subject) if principal.email in self.approved else None


def verify(token, audience):
    assert audience == "test-client"
    if token == "invalid":
        raise ValueError("invalid")
    email = {
        "approved": "Approved@example.com", "unverified": "Approved@example.com",
        "gmail": "Name.With.Dots@gmail.com", "malformed": "not-an-email",
    }.get(token, "other@example.com")
    return {
        "sub": "subject-1",
        "email": email,
        "email_verified": token != "unverified",
        "exp": int(time.time()) + 3600,
    }


def setup():
    store = Store()
    app = create_app(
        settings=make_settings(), repository=FakeRepository(), task_enqueuer=FakeTaskEnqueuer(),
        processor=FakeProcessor(), subscriber_repository=store, token_verifier=verify,
    )
    return TestClient(app), store


def test_signup_and_login_are_idempotent_and_subject_scoped():
    client, store = setup()
    headers = {"Authorization": "Bearer approved"}
    assert client.get("/api/v1/subscribers/me", headers=headers).status_code == 403
    for _ in range(2):
        response = client.post("/api/v1/subscribers/signup", headers=headers, json={"paper_only_acknowledged": True})
        assert response.status_code == 200
        assert response.json()["subscriber_id"] == "account-1"
        assert response.json()["display_name"] == "approved"
        assert "email" not in response.json()
        assert response.headers["cache-control"] == "no-store"
    assert len(store.accounts) == 1
    logged_in = client.get("/api/v1/subscribers/me", headers=headers).json()
    assert logged_in["subscriber_id"] == "account-1"
    assert logged_in["display_name"] == "approved"
    store.approved.clear()
    assert client.get("/api/v1/subscribers/me", headers=headers).status_code == 403


def test_signup_requires_verified_preapproved_google_identity_and_acknowledgement():
    client, store = setup()
    url = "/api/v1/subscribers/signup"
    assert client.post(url, json={"paper_only_acknowledged": True}).status_code == 401
    for token in ("invalid", "unverified"):
        assert client.post(url, headers={"Authorization": f"Bearer {token}"}, json={"paper_only_acknowledged": True}).status_code == 401
    assert client.post(url, headers={"Authorization": "Bearer approved"}, json={"paper_only_acknowledged": False}).status_code == 422
    assert store.calls == 0
    assert client.post(url, headers={"Authorization": "Bearer outsider"}, json={"paper_only_acknowledged": True}).status_code == 403
    assert not store.accounts


def test_subscriber_identity_does_not_grant_staff_access():
    client, _ = setup()
    headers = {"Authorization": "Bearer approved"}
    assert client.post("/api/v1/subscribers/signup", headers=headers, json={"paper_only_acknowledged": True}).status_code == 200
    assert client.get("/api/v1/signals", headers=headers).status_code == 403


def test_display_name_supports_gmail_and_rejects_malformed_email_before_signup():
    client, store = setup()
    store.approved.add("name.with.dots@gmail.com")
    headers = {"Authorization": "Bearer gmail"}
    response = client.post("/api/v1/subscribers/signup", headers=headers, json={"paper_only_acknowledged": True})
    assert response.json()["display_name"] == "name.with.dots"
    assert client.get("/api/v1/subscribers/me", headers=headers).json()["display_name"] == "name.with.dots"
    calls = store.calls
    headers = {"Authorization": "Bearer malformed"}
    assert client.post("/api/v1/subscribers/signup", headers=headers, json={"paper_only_acknowledged": True}).status_code == 401
    assert client.get("/api/v1/subscribers/me", headers=headers).status_code == 401
    assert store.calls == calls
