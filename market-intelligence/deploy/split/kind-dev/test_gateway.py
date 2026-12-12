import json
import os
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen


@unittest.skipUnless(os.environ.get("MI_KIND_DEV_URL"), "requires running kind-dev gateway")
class GatewayTest(unittest.TestCase):
    def request(self, path, method="GET"):
        request = Request(os.environ["MI_KIND_DEV_URL"] + path, method=method)
        try:
            response = urlopen(request, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def test_real_client_and_anonymous_denial(self):
        status, config = self.request("/api/v1/config")
        self.assertEqual(status, 200)
        self.assertTrue(config["oauth_client_id"].endswith(".apps.googleusercontent.com"))
        for path in ("/api/v1/subscribers/me", "/api/v1/subscribers/gameday/games"):
            self.assertEqual(self.request(path)[0], 401)

    def test_write_policy_and_askmike_authentication(self):
        writes_enabled = os.environ.get("MI_KIND_DEV_WRITES") == "1"
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            for path in ("/api/v1/subscribers/signup", "/api/v1/subscribers/gameplan/preview",
                         "/api/v1/subscribers/gameplan/plans"):
                status, body = self.request(path, method)
                allowed = writes_enabled and method == "POST" and path.endswith(("/preview", "/plans"))
                self.assertEqual(status, 401 if allowed else 403, (method, path))
                if not allowed:
                    self.assertIn("Writes are disabled", body["detail"])
        status, body = self.request("/api/v1/subscribers/askmike", "POST")
        self.assertEqual(status, 401 if os.environ.get("MI_KIND_ASKMIKE") == "1" else 403)

    def test_playerintel_reader_returns_database_data(self):
        status, body = self.request("/api/v1/playerintel/injuries?limit=1")
        self.assertEqual(status, 200)
        self.assertIsInstance(body["items"], list)
        self.assertEqual(body["limit"], 1)
        self.assertIn("has_more", body)


if __name__ == "__main__":
    unittest.main()
