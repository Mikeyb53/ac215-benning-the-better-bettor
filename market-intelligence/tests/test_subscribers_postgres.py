"""Opt-in migration and repository tests against an empty disposable subscriber_test DB."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
from urllib.parse import urlsplit

import psycopg2
import pytest

from market_intelligence.shared.auth import Principal
from market_intelligence.shared.subscribers import SubscriberRepository


@pytest.fixture(scope="module")
def database():
    url = os.getenv("SUBSCRIBER_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires a disposable subscriber_test PostgreSQL database")
    if urlsplit(url).path != "/subscriber_test":
        raise ValueError("SUBSCRIBER_TEST_DATABASE_URL must name subscriber_test")

    class LocalDatabase:
        def __init__(self, *, runtime=False):
            self.runtime = runtime

        @contextmanager
        def connection(self):
            connection = psycopg2.connect(url)
            try:
                if self.runtime:
                    with connection.cursor() as cursor:
                        cursor.execute("SET ROLE subscriber_test_runtime")
                yield connection
            finally:
                connection.close()

    db = LocalDatabase()
    migration = Path(__file__).resolve().parents[2] / "Sql/market_intel/010_subscriber_accounts.sql"
    with db.connection() as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute("CREATE SCHEMA market_intel")
            cursor.execute(migration.read_text())
            cursor.execute("INSERT INTO market_intel.subscriber_invitations(email) VALUES (%s)", ("approved@example.com",))
            cursor.execute("CREATE ROLE subscriber_test_runtime NOLOGIN")
            cursor.execute("GRANT USAGE ON SCHEMA market_intel TO subscriber_test_runtime")
            cursor.execute("GRANT SELECT ON market_intel.subscriber_invitations TO subscriber_test_runtime")
            cursor.execute("GRANT SELECT, INSERT ON market_intel.subscriber_accounts TO subscriber_test_runtime")
    return db, LocalDatabase(runtime=True)


def test_signup_concurrency_revocation_and_identity(database):
    admin, runtime = database
    repository = SubscriberRepository(runtime)
    approved = Principal(subject="google-1", email="approved@example.com")
    assert repository.login(approved) is None
    assert repository.signup(Principal(subject="outsider", email="outsider@example.com")) is None
    with ThreadPoolExecutor(max_workers=4) as executor:
        accounts = list(executor.map(repository.signup, [approved] * 4))
    assert len({account["subscriber_id"] for account in accounts}) == 1
    assert repository.login(Principal(subject="google-1", email="changed@example.com"))["subscriber_id"] == accounts[0]["subscriber_id"]
    assert repository.signup(Principal(subject="different-subject", email="approved@example.com")) is None
    with admin.connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE market_intel.subscriber_invitations SET active = FALSE WHERE email = %s", (approved.email,))
        connection.commit()
    assert repository.login(approved) is None
    assert repository.signup(approved) is None
