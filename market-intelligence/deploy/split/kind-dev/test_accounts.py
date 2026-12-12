import importlib.util
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class AccountsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        variables = {
            "OAUTH_CLIENT_ID": "test-client",
            "CLOUD_SQL_INSTANCE": "test:region:instance",
            "DATABASE_NAME": "test",
            "DATABASE_USER": "test-user",
            "DATABASE_URL": "",
        }
        with patch.dict(os.environ, variables):
            spec = importlib.util.spec_from_file_location(
                "local_accounts", Path(__file__).with_name("accounts.py")
            )
            cls.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.module)
        cls.client = TestClient(cls.module.app)

    def test_authentication_and_signup_disabled(self):
        self.assertEqual(self.client.get("/api/v1/config").json(), {"oauth_client_id": "test-client"})
        self.assertEqual(self.client.get("/api/v1/subscribers/me").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/subscribers/signup", json={}).status_code, 404)

        principal_claims = {
            "email": "subscriber@example.com", "sub": "subject",
            "email_verified": True, "exp": int(time.time()) + 600,
        }
        with patch.object(self.module.app.state, "token_verifier", return_value=principal_claims), \
             patch.object(self.module.subscriber_repository, "login", return_value={"subscriber_id": "123"}):
            response = self.client.get(
                "/api/v1/subscribers/me", headers={"Authorization": "Bearer test"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["subscriber_id"], "123")


if __name__ == "__main__":
    unittest.main()
