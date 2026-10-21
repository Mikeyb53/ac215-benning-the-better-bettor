"""Persist trusted host snapshots delivered over stdin by the VM collector."""

import json
import logging
import os
import sys
from contextlib import closing

import psycopg2


def main() -> None:
    observation = json.load(sys.stdin)
    if not isinstance(observation, dict) or observation.get("event") != "host_snapshot":
        raise ValueError("Expected a host_snapshot observation.")
    with closing(psycopg2.connect(os.environ["DATABASE_URL"], connect_timeout=10)) as connection:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout = '10s'")
                cursor.execute(
                    """
                    INSERT INTO pipeline_ops.host_observations (observed_at, source, details)
                    VALUES (%s, 'systemd', %s::jsonb)
                    """,
                    (observation["observed_at"], json.dumps(observation["details"])),
                )


if __name__ == "__main__":
    try:
        main()
    except psycopg2.Error as error:
        logging.error("host_snapshot_persist_failed error_category=%s", type(error).__name__)
        sys.exit(1)
