import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app import config, subscriber_proxy


class SubscriberProxyTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        subscriber_proxy.install_subscriber_proxy(app)
        self.client = TestClient(app)

    def test_unconfigured_fails_closed(self):
        with patch.object(config, "SUBSCRIBER_API_URL", ""):
            response = self.client.get("/subscriber/config")
        self.assertEqual(response.status_code, 503)

    def test_subscriber_approval_verification_fails_closed(self):
        app = FastAPI()

        @app.get("/read", dependencies=[Depends(subscriber_proxy.require_approved_subscriber)])
        def read():
            return {"ok": True}

        client = TestClient(app)
        upstream = AsyncMock()
        upstream.__aenter__.return_value = upstream
        token = {"Authorization": "Bearer user-token"}
        with (patch.object(config, "SUBSCRIBER_API_URL", "https://accounts.example"),
              patch.object(config, "SUBSCRIBER_SERVICE_AUTH", False),
              patch.object(subscriber_proxy.httpx, "AsyncClient", return_value=upstream)):
            self.assertEqual(client.get("/read").status_code, 401)
            for status, data, expected in [(200, {"subscriber_id": "approved"}, 200),
                                           (200, {}, 503), (401, {}, 401), (403, {}, 403),
                                           (503, {}, 503)]:
                upstream.get.return_value = httpx.Response(
                    status, json=data, request=httpx.Request("GET", "https://accounts.example"))
                self.assertEqual(client.get("/read", headers=token).status_code, expected)
            upstream.get.assert_awaited_with("https://accounts.example/api/v1/subscribers/me", headers=token)

    def test_public_playerintel_is_read_only_without_user_or_access_code(self):
        calls = []

        class FakeClient:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                pass

            async def request(self, method, url, **kwargs):
                calls.append((method, url, kwargs))
                return httpx.Response(200, json={"items": []})

        with (
            patch.object(config, "PLAYERINTEL_API_URL", "https://players.example"),
            patch.object(config, "SUBSCRIBER_SERVICE_AUTH", True),
            patch.object(subscriber_proxy.clients, "_id_token", return_value="service-token") as token,
            patch.object(subscriber_proxy.httpx, "AsyncClient", FakeClient),
        ):
            response = self.client.get("/playerintel/injuries?team=Harvard&limit=25&offset=25",
                                       headers={"Authorization": "Bearer unrelated-user"})
            self.assertEqual(self.client.post("/playerintel/injuries").status_code, 405)
            self.assertEqual(self.client.get("/playerintel/admin").status_code, 404)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(calls[0][:2], ("GET", "https://players.example/api/v1/playerintel/injuries"))
        self.assertEqual(dict(calls[0][2]["params"]), {"team": "Harvard", "limit": "25", "offset": "25"})
        self.assertNotIn("Authorization", calls[0][2]["headers"])
        self.assertIn("X-Serverless-Authorization", calls[0][2]["headers"])
        token.assert_called_once_with("https://players.example")

    def test_playerintel_configuration_and_outages_fail_explicitly(self):
        with patch.object(config, "PLAYERINTEL_API_URL", ""):
            response = self.client.get("/playerintel/injuries")
        self.assertEqual(response.status_code, 503)
        self.assertIn("PlayerIntel", response.json()["detail"])
        with (
            patch.object(config, "PLAYERINTEL_API_URL", "http://players.example"),
            patch.object(config, "SUBSCRIBER_SERVICE_AUTH", False),
            patch.object(subscriber_proxy.httpx, "AsyncClient", side_effect=httpx.ConnectError("unavailable")),
        ):
            response = self.client.get("/playerintel/injuries")
        self.assertEqual(response.status_code, 503)
        self.assertIn("PlayerIntel", response.json()["detail"])

    def test_askmike_uses_playerintel_upstream_and_preserves_subscriber_identity(self):
        calls = []

        class FakeClient:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                pass

            async def request(self, method, url, **kwargs):
                calls.append((method, url, kwargs))
                return httpx.Response(429, json={"detail": "Question limit reached"}, headers={"Retry-After": "3600"})

        with (
            patch.object(config, "PLAYERINTEL_API_URL", "https://players.example"),
            patch.object(config, "SUBSCRIBER_SERVICE_AUTH", True),
            patch.object(subscriber_proxy.clients, "_id_token", return_value="service-token") as token,
            patch.object(subscriber_proxy.httpx, "AsyncClient", FakeClient),
        ):
            response = self.client.post("/subscriber/askmike", headers={"Authorization": "Bearer user-token"},
                                        json={"game_id": "game", "question": "News?"})
        assert response.status_code == 429
        assert response.headers["retry-after"] == "3600"
        assert calls[0][:2] == ("POST", "https://players.example/api/v1/subscribers/askmike")
        assert calls[0][2]["headers"]["Authorization"] == "Bearer user-token"
        assert b'"game_id":"game"' in calls[0][2]["content"]
        token.assert_called_once_with("https://players.example")

    def test_signup_preserves_user_and_service_identity(self):
        calls = []

        class FakeClient:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                pass

            async def request(self, method, url, **kwargs):
                calls.append((method, url, kwargs))
                return httpx.Response(200, json={"subscriber_id": "id"})

        with (
            patch.object(config, "SUBSCRIBER_API_URL", "https://subscriber.example"),
            patch.object(config, "SUBSCRIBER_SERVICE_AUTH", True),
            patch.object(subscriber_proxy.clients, "_id_token", return_value="service-token"),
            patch.object(subscriber_proxy.httpx, "AsyncClient", FakeClient),
        ):
            response = self.client.post(
                "/subscriber/signup", headers={"Authorization": "Bearer user-token"},
                json={"paper_only_acknowledged": True},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        method, url, values = calls[0]
        self.assertEqual((method, url), ("POST", "https://subscriber.example/api/v1/subscribers/signup"))
        self.assertEqual(values["headers"]["Authorization"], "Bearer user-token")
        self.assertEqual(values["headers"]["X-Serverless-Authorization"], "Bearer service-token")
        self.assertEqual(values["headers"]["Content-Type"], "application/json")
        self.assertIn(b'"paper_only_acknowledged":true', values["content"])

    def test_upstream_errors_are_visible(self):
        class FakeClient:
            def __init__(self, **_kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                pass

            async def request(self, *_args, **_kwargs):
                return httpx.Response(403, json={"detail": "Not approved"})

        with (
            patch.object(config, "SUBSCRIBER_API_URL", "https://subscriber.example"),
            patch.object(config, "SUBSCRIBER_SERVICE_AUTH", False),
            patch.object(subscriber_proxy.httpx, "AsyncClient", FakeClient),
        ):
            response = self.client.get("/subscriber/me", headers={"Authorization": "Bearer user-token"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"detail": "Not approved"})

    def test_tools_forward_only_subscriber_paths_and_preserve_query(self):
        calls = []

        class FakeClient:
            def __init__(self, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def request(self, method, url, **kwargs):
                calls.append((method, url, kwargs))
                return httpx.Response(200, json={"items": []})

        with (
            patch.object(config, "SUBSCRIBER_API_URL", "https://subscriber.example"),
            patch.object(config, "SUBSCRIBER_SERVICE_AUTH", False),
            patch.object(subscriber_proxy.httpx, "AsyncClient", FakeClient),
        ):
            response = self.client.get("/subscriber/gameplan/plans?limit=10&offset=20")
            self.assertEqual(response.status_code, 200)
            history = self.client.get("/subscriber/gameday/games/game-1/odds-history?limit=10")
            self.assertEqual(history.status_code, 200)
            self.assertEqual(self.client.get("/subscriber/gameadmin").status_code, 404)
            self.assertEqual(self.client.get("/subscriber/gameplan/plans/not-uuid/results").status_code, 422)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], "https://subscriber.example/api/v1/subscribers/gameplan/plans")
        self.assertEqual(dict(calls[0][2]["params"]), {"limit": "10", "offset": "20"})
        self.assertEqual(calls[1][1], "https://subscriber.example/api/v1/subscribers/gameday/games/game-1/odds-history")
        self.assertEqual(dict(calls[1][2]["params"]), {"limit": "10"})
