#!/usr/bin/env python3
"""Export an immutable score/quote snapshot from the canonical Cloud SQL views."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os

from google.auth import impersonated_credentials
from google.cloud import storage
from google.cloud.sql.connector import Connector
from google.oauth2 import service_account

SCHEMA_VERSION = "weekly-risk-data-v1"
SCORE_SQL = """
SELECT game_id, canonical_contest_id, commence_time, sport_key, home_team, away_team,
       home_score, away_score, completed, last_update, source_score_game_id,
       score_source_kickoff, score_status, mapping_status
FROM market_intel.contest_scores_at(%s::timestamptz)
WHERE sport_key='americanfootball_ncaaf'
ORDER BY commence_time, canonical_contest_id
"""
QUOTE_SQL = """
WITH eligible AS (
    SELECT game_id, canonical_contest_id, sport_key, home_team, away_team,
           commence_time, source_game_id, source_scheduled_kickoff, snapshot_id,
           bookmaker_key, snapshot_timestamp, home_spread, home_spread_price,
           away_spread, away_spread_price, home_h2h_price, away_h2h_price,
           quote_source_kickoff,
           row_number() OVER (
               PARTITION BY canonical_contest_id, bookmaker_key
               ORDER BY snapshot_timestamp DESC, snapshot_id DESC, bookmaker_key
           ) AS quote_rank
    FROM market_intel.gameday_quote_history
    WHERE sport_key='americanfootball_ncaaf'
      AND mapping_status IN ('exact', 'reconciled')
      AND snapshot_timestamp < commence_time
      AND snapshot_timestamp < quote_source_kickoff
      AND snapshot_timestamp <= %s::timestamptz
)
SELECT game_id, canonical_contest_id, sport_key, home_team, away_team, commence_time,
       source_game_id, source_scheduled_kickoff, snapshot_id, bookmaker_key,
       snapshot_timestamp, home_spread, home_spread_price, away_spread,
       away_spread_price, home_h2h_price, away_h2h_price, quote_source_kickoff
FROM eligible
WHERE quote_rank=1
ORDER BY commence_time, canonical_contest_id
"""
QUERY_SHA256 = hashlib.sha256((SCORE_SQL + "\n" + QUOTE_SQL).encode()).hexdigest()


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


def _rows(cursor):
    names = [column[0] for column in cursor.description]
    return [
        {name: _iso(value) for name, value in zip(names, row)}
        for row in cursor.fetchall()
    ]


def _connect(args, source_credentials):
    target = impersonated_credentials.Credentials(
        source_credentials=source_credentials,
        target_principal=args.runtime_service_account,
        target_scopes=["https://www.googleapis.com/auth/cloud-platform"],
        lifetime=600,
    )
    connector = Connector(credentials=target, timeout=30)
    connection = connector.connect(
        args.instance, "pg8000", user=args.database_user, db=args.database,
        enable_iam_auth=True,
    )
    return connector, connection


def export_dataset(args) -> dict:
    credential_path = args.credentials_file or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    if not credential_path:
        raise ValueError("supply --credentials-file or GOOGLE_APPLICATION_CREDENTIALS")
    source_credentials = service_account.Credentials.from_service_account_file(
        credential_path, scopes=["https://www.googleapis.com/auth/cloud-platform"],
    )
    connector, connection = _connect(args, source_credentials)
    try:
        cursor = connection.cursor()
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SELECT transaction_timestamp()")
        as_of = cursor.fetchone()[0]
        cursor.execute(SCORE_SQL, (as_of,))
        all_score_rows = _rows(cursor)
        games = [
            {
                **row,
                "game_id": row["canonical_contest_id"],
                "completed": row["completed"] is True,
            }
            for row in all_score_rows
            if row["completed"] is True
            and row["mapping_status"] in {"exact", "reconciled"}
            and row["home_score"] is not None
            and row["away_score"] is not None
        ]
        cursor.execute(QUOTE_SQL, (as_of,))
        quotes = _rows(cursor)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "as_of": _iso(as_of),
            "data_vintage_policy": "current_revision_backtest",
            "score_source": "market_intel.contest_scores_at",
            "quote_source": "market_intel.gameday_quote_history",
            "source_query_sha256": QUERY_SHA256,
            "coverage": {
                "score_rows": len(all_score_rows),
                "eligible_completed_games": len(games),
                "quotes_latest_valid_pregame_per_contest_book": len(quotes),
                "excluded_unresolved_scores": sum(
                    row["completed"] is not True
                    or row["mapping_status"] not in {"exact", "reconciled"}
                    for row in all_score_rows
                ),
            },
            "games": games,
            "quotes": quotes,
        }
        connection.rollback()
    finally:
        connection.close()
        connector.close()

    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    dataset_sha256 = hashlib.sha256(raw).hexdigest()
    source_as_of = as_of.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    object_name = (
        f"{args.prefix.rstrip('/')}/datasets/{source_as_of}-{dataset_sha256[:16]}.json"
    )
    bucket = storage.Client(
        project=args.project, credentials=source_credentials,
    ).bucket(args.bucket)
    blob = bucket.blob(object_name)
    blob.metadata = {
        "sha256": dataset_sha256,
        "schema_version": SCHEMA_VERSION,
        "data_vintage_policy": "current_revision_backtest",
        "source_query_sha256": QUERY_SHA256,
    }
    blob.upload_from_string(raw, content_type="application/json", if_generation_match=0)
    result = {
        "dataset_uri": f"gs://{args.bucket}/{object_name}",
        "dataset_sha256": dataset_sha256,
        "source_query_sha256": QUERY_SHA256,
        "as_of": _iso(as_of),
        "coverage": payload["coverage"],
        "uploaded_generation": blob.generation,
    }
    print(json.dumps(result, sort_keys=True))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="ac215-l3d-labs")
    parser.add_argument("--region", default="us-east1")
    parser.add_argument("--instance", default="ac215-l3d-labs:us-east1:l3d-labs-database")
    parser.add_argument("--database", default="bettor_db")
    parser.add_argument(
        "--database-user", default="market-intel-runtime-648@ac215-l3d-labs.iam",
    )
    parser.add_argument(
        "--runtime-service-account",
        default="market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com",
    )
    parser.add_argument("--bucket", default="mega-pipeline-l3d-bucket")
    parser.add_argument("--prefix", default="weekly-risk-agent")
    parser.add_argument("--credentials-file")
    export_dataset(parser.parse_args(argv))


if __name__ == "__main__":
    main()
