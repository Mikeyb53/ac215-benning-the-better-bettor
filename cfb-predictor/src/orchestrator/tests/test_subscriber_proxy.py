import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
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
