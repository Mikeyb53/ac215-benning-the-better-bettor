"""Database connection factory supporting local URL and Cloud SQL IAM auth."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Generator

import psycopg2
from google.cloud.sql.connector import Connector

from market_intelligence.shared.config import Settings


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._connector: Connector | None = None

    def connect(self):
        if self.settings.database_url:
            return psycopg2.connect(self.settings.database_url)
        if not (
            self.settings.cloud_sql_instance
            and self.settings.database_name
            and self.settings.database_user
        ):
            raise RuntimeError(
                "Configure DATABASE_URL or all Cloud SQL IAM connection settings."
            )
        if self._connector is None:
            self._connector = Connector()
        return self._connector.connect(
            self.settings.cloud_sql_instance,
            "pg8000",
            user=self.settings.database_user,
            db=self.settings.database_name,
            enable_iam_auth=True,
        )

    @contextmanager
    def connection(self) -> Generator[object, None, None]:
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()

    def close(self) -> None:
        if self._connector is not None:
            self._connector.close()
            self._connector = None
