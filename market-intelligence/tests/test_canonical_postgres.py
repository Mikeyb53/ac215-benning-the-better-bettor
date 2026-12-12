"""Opt-in end-to-end checks; URL must name an empty disposable PostgreSQL DB."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit

import numpy as np
import psycopg2
import pytest

from market_intelligence.services.core.betting_agent import (
    BettingAgentRepository, RecommendationApprovalRequest,
)
from market_intelligence.domain.game_replay import GameReplayRepository
from market_intelligence.domain.gameday import GamedaySqlRepository
from market_intelligence.domain.weekly_agent import ACTION_ORDER, DATA_VINTAGE_POLICY

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[2]


class LocalDatabase:
    def __init__(self, url):
        self.url = url

    def connect(self):
        return psycopg2.connect(self.url)

    @contextmanager
    def connection(self):
        connection = self.connect()
        try:
            yield connection
        finally:
            connection.close()


@pytest.fixture(scope="module")
def stores():
    url = os.getenv("CANONICAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires an empty disposable DB via CANONICAL_TEST_DATABASE_URL")
    database = LocalDatabase(url)
    with database.connection() as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute((ROOT / "Sql/setup_bb_historical_odds.sql").read_text())
            cursor.execute((ROOT / "Sql/market_intel/001_initial_schema.sql").read_text())
            # Only alias metadata is needed; never call embedding/cloud services.
            cursor.execute("""
                CREATE TABLE market_intel.game_team_embeddings (
                    team_id BIGSERIAL PRIMARY KEY, team_name TEXT UNIQUE);
                CREATE TABLE market_intel.team_name_lookup (
                    signal_team_name TEXT, candidate_rank INTEGER, game_team_id BIGINT,
                    review_status TEXT, refreshed_at TIMESTAMPTZ);
            """)
            for name in (
                "002_gameday_intel.sql", "003_game_replay.sql",
                "004_canonical_contests.sql", "005_overnight_contests.sql",
                "006_hybrid_game_replay.sql",
                "007_contest_24_hour_window.sql",
                "008_gameplan.sql",
                "009_weekly_betting_agent.sql",
            ):
                if name == "004_canonical_contests.sql":
                    cursor.execute("""
                        CREATE VIEW market_intel.gameday_intel_l3d AS
                        SELECT g.home_team,g.away_team,date(g.commence_time) AS commence_date,
                            s.home_score,s.away_score,s.completed,
                            m.snapshot_id,m.bookmaker_key,m.snapshot_timestamp,
                            m.home_spread,m.home_spread_price,m.away_spread,m.away_spread_price,
                            m.home_h2h_price,m.away_h2h_price,
                            '[]'::json AS home_injury_sum,'[]'::json AS away_injury_sum
                        FROM game_tracker.games g
                        LEFT JOIN game_tracker.scores s USING(game_id)
                        LEFT JOIN game_tracker.market_snapshots m USING(game_id);
                        CREATE ROLE legacy_view_reader NOLOGIN;
                        GRANT SELECT ON market_intel.gameday_intel_l3d TO legacy_view_reader;
                    """)
                cursor.execute((ROOT / "Sql/market_intel" / name).read_text())
            cursor.execute("""
                INSERT INTO game_tracker.sports VALUES ('americanfootball_ncaaf', NULL, NULL);
                INSERT INTO game_tracker.bookmakers VALUES ('fixture', 'Fixture');
                INSERT INTO game_tracker.games (game_id,sport_key,home_team,away_team,commence_time)
                VALUES
                ('0350ed4db31d4abc','americanfootball_ncaaf','Arizona Wildcats','TCU Horned Frogs','2026-11-07 03:15Z'),
                ('6bd531a9663a5324','americanfootball_ncaaf','Arizona Wildcats','TCU Horned Frogs','2026-11-07 03:18Z'),
                ('751ad8f2375a7fbf','americanfootball_ncaaf','Arizona Wildcats','TCU Horned Frogs','2026-11-07 03:30Z');
                INSERT INTO game_tracker.scores VALUES ('751ad8f2375a7fbf',29,28,true,'2026-11-07 12:36:19Z');
                INSERT INTO game_tracker.market_snapshots
                (game_id,bookmaker_key,snapshot_timestamp,home_spread,away_spread,
                 home_spread_price,away_spread_price,home_h2h_price,away_h2h_price)
                SELECT '0350ed4db31d4abc','fixture','2026-11-07 01:00Z'::timestamptz
                       + n * interval '1 minute',-2.5,2.5,-110,-110,-150,130
                FROM generate_series(1,59) n;
                UPDATE game_tracker.market_snapshots SET home_h2h_price=NULL
                WHERE snapshot_timestamp='2026-11-07 01:01Z';
            """)
    return database, GameReplayRepository(database), GamedaySqlRepository(database)


def run_replay(store, **filters):
    run_id = store.create_run(created_by="disposable-test", **filters)
    while True:
        claimed = store.claim_run()
        if claimed is None:
            break
        store.process_run(claimed, batch_limit=17)
    return store.run_detail(run_id, limit=200)


def test_gametime_schedule_status_and_pregame_boundaries(stores, request):
    database, _, gameday = stores
    now = datetime(2026, 11, 28, 18, tzinfo=UTC)
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO game_tracker.games (game_id,sport_key,home_team,away_team,commence_time)
            VALUES
            ('gt-ucla-old','americanfootball_ncaaf','UCLA Bruins','USC Trojans','2026-11-28 16:00Z'),
            ('gt-ucla-new','americanfootball_ncaaf','UCLA Bruins','USC Trojans','2026-11-28 20:30Z'),
            ('gt-nw-old','americanfootball_ncaaf','Northwestern Wildcats','Illinois Fighting Illini','2026-11-28 16:00Z'),
            ('gt-nw-new','americanfootball_ncaaf','Northwestern Wildcats','Illinois Fighting Illini','2026-11-28 17:30Z'),
            ('gt-final','americanfootball_ncaaf','Final Home','Final Away','2026-11-28 17:00Z'),
            ('gt-expired','americanfootball_ncaaf','Expired Home','Expired Away','2026-11-28 12:00Z'),
            ('gt-no-odds','americanfootball_ncaaf','No Odds Home','No Odds Away','2026-11-28 17:00Z');
            INSERT INTO game_tracker.market_snapshots (game_id,bookmaker_key,snapshot_timestamp,home_h2h_price)
            VALUES
            ('gt-ucla-old','fixture','2026-11-22 11:55Z',-120),
            ('gt-ucla-new','fixture','2026-11-28 11:55Z',-130),
            ('gt-ucla-old','fixture','2026-11-28 19:00Z',-140),
            ('gt-ucla-new','fixture','2026-11-28 16:30Z',-150),
            ('gt-nw-old','fixture','2026-09-03 11:55Z',-120),
            ('gt-nw-new','fixture','2026-11-28 11:55Z',-130);
            INSERT INTO game_tracker.scores VALUES ('gt-final',20,10,true,'2026-11-28 17:50Z');
        """)
        connection.commit()
    def cleanup():
        ids = ["gt-ucla-old", "gt-ucla-new", "gt-nw-old", "gt-nw-new",
               "gt-final", "gt-expired", "gt-no-odds"]
        with database.connection() as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM game_tracker.market_snapshots WHERE game_id = ANY(%s)", (ids,))
            cursor.execute("DELETE FROM game_tracker.scores WHERE game_id = ANY(%s)", (ids,))
            cursor.execute("DELETE FROM game_tracker.games WHERE game_id = ANY(%s)", (ids,))
            connection.commit()
    request.addfinalizer(cleanup)
    games = {item["home_team"]: item for item in gameday.list_upcoming(as_of=now, limit=100)}
    ucla = games["UCLA Bruins"]
    assert ucla["commence_time"] == datetime(2026, 11, 28, 16, tzinfo=UTC)
    assert ucla["display_commence_time"] == datetime(2026, 11, 28, 20, 30, tzinfo=UTC)
    assert ucla["schedule_conflict"] and ucla["game_status"] == "scheduled"
    northwestern = games["Northwestern Wildcats"]
    assert northwestern["display_commence_time"] == datetime(2026, 11, 28, 17, 30, tzinfo=UTC)
    assert northwestern["game_status"] == "started"
    assert games["No Odds Home"]["schedule_observed_at"] is None
    assert games["No Odds Home"]["game_status"] == "started"
    assert "Final Home" not in games and "Expired Home" not in games
    raw = gameday.load_game("gt-ucla-new", as_of=now)
    assert raw is not None
    assert all(item["snapshot_timestamp"] < ucla["commence_time"] for item in raw["quotes"])
    quotes = gameday.quote_history("gt-ucla-new", as_of=now, now=now, limit=100, offset=0)
    assert quotes and all(item["snapshot_timestamp"] < ucla["commence_time"] for item in quotes)
    assert gameday.load_game("gt-final", as_of=now) is None
    assert gameday.quote_history("gt-final", as_of=now, now=now, limit=10, offset=0) is None
    assert gameday.load_game("gt-nw-new", as_of=now) is not None
    assert gameday.quote_history("gt-nw-new", as_of=now, now=now, limit=10, offset=0) is not None


def test_split_source_ids_all_quotes_training_and_no_invented_forecasts(stores):
    database, replay, gameday = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM market_intel.gameday_market_quotes")
        assert cursor.fetchone()[0] == 1
        cursor.execute("SELECT count(*) FROM market_intel.gameday_quote_history")
        assert cursor.fetchone()[0] == 59
        cursor.execute("""
            SELECT count(*),count(DISTINCT snapshot_id),min(home_score),min(away_score)
            FROM market_intel.gameday_intel_l3d
        """)
        assert cursor.fetchone() == (59, 59, 29, 28)
        cursor.execute("""
            SELECT has_table_privilege(
                'legacy_view_reader','market_intel.gameday_intel_l3d','SELECT')
        """)
        assert cursor.fetchone()[0]
        cursor.execute("""
            SELECT column_name FROM information_schema.columns
            WHERE table_schema='market_intel' AND table_name='gameday_intel_l3d'
            ORDER BY ordinal_position LIMIT 17
        """)
        assert [row[0] for row in cursor.fetchall()] == [
            "home_team", "away_team", "commence_date", "home_score", "away_score",
            "completed", "snapshot_id", "bookmaker_key", "snapshot_timestamp",
            "home_spread", "home_spread_price", "away_spread", "away_spread_price",
            "home_h2h_price", "away_h2h_price", "home_injury_sum", "away_injury_sum",
        ]
        cursor.execute("SELECT home_score,away_score,source_game_ids FROM market_intel.gameday_intel")
        home, away, sources = cursor.fetchone()
        assert (home, away, len(sources)) == (29, 28, 3)
        cursor.execute("SELECT count(*) FROM market_intel.contest_scores_at('2026-11-07 10:00Z') WHERE completed")
        assert cursor.fetchone()[0] == 0
        cursor.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            VALUES ('future','americanfootball_ncaaf','Arizona Wildcats','Other',%s)""",
            (datetime.now(UTC) + timedelta(days=1),))
        connection.commit()
    raw = gameday.load_game("future", as_of=datetime.now(UTC))
    assert len(raw["history"]) == 1
    detail = run_replay(replay, team="TCU")
    assert detail["summary"]["ledger_rows"] == 118
    assert detail["summary"]["strategy_summary"]["model"]["wagers"] == 0
    assert detail["summary"]["strategy_summary"]["baseline"]["no_wager_rows"] == 1
    assert len(detail["ledger"]) == 118
    assert {r["source_game_id"] for r in detail["ledger"]} == {"0350ed4db31d4abc"}
    assert {r["source_score_game_id"] for r in detail["ledger"]} == {"751ad8f2375a7fbf"}
    assert all(r["model_status"] == "no_wager" and r["model_forecast"] is None for r in detail["ledger"])
    assert {r["forecast_origin"] for r in detail["ledger"]} == {"unavailable"}
    assert all(r["source_cutoff"] == r["quote_timestamp"] for r in detail["ledger"])
    assert detail["summary"]["forecast_origin_counts"] == {
        "recorded": 0, "reconstructed": 0, "unavailable": 118,
    }
    assert "availability proxy" in detail["summary"]["data_vintage_note"]
    assert all(r["actual_home_score"] == 29 and r["actual_away_score"] == 28 for r in detail["ledger"])
    assert len(replay.game_list(team="TCU")) == 1
    assert replay.game_detail("751ad8f2375a7fbf")["game"]["game_id"] == "0350ed4db31d4abc"
    assert gameday.list_upcoming(as_of=datetime.now(UTC), limit=10)[0]["game_id"] == "future"
    assert any(g["game_id"] == "future" for g in replay.capture_candidates(as_of=datetime.now(UTC), limit=10))


def test_safe_source_projection_survives_kickoff_revision_without_backdating(stores):
    database, replay, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""INSERT INTO market_intel.game_replay_projections
            (game_id,phase,generated_at,as_of,scheduled_kickoff,status,model_version,
             model_config_hash,training_data_hash,training_games,forecast)
            VALUES ('751ad8f2375a7fbf','initial','2026-11-07 01:00Z','2026-11-07 01:00Z',
                    '2026-11-07 03:30Z','succeeded','fixture',%s,%s,32,
                    '{"home_points":30,"away_points":28,"home_margin":2,"total_points":58}'),
                   ('6bd531a9663a5324','initial','2026-11-07 03:16Z','2026-11-07 03:16Z',
                    '2026-11-07 03:18Z','succeeded','late-fixture',%s,%s,32,
                    '{"home_points":99,"away_points":0,"home_margin":99,"total_points":99}'),
                   ('6bd531a9663a5324','final','2026-11-07 02:00Z','2026-11-07 02:00Z',
                    '2026-11-07 03:18Z','succeeded','future-quote-fixture',%s,%s,32,
                    '{"home_points":99,"away_points":0,"home_margin":99,"total_points":99}')""",
            ("a" * 64, "b" * 64, "a" * 64, "b" * 64, "a" * 64, "b" * 64))
        connection.commit()
    detail = run_replay(replay, team="TCU")
    assert all(r["model_forecast"]["home_points"] == 30 for r in detail["ledger"])
    assert {r["forecast_origin"] for r in detail["ledger"]} == {"recorded"}
    assert all(r["projection_generated_at"] <= r["quote_timestamp"] for r in detail["ledger"])
    assert all(r["projection_generated_at"] < r["scheduled_kickoff"] for r in detail["ledger"])
    # Past captures remain impossible; no November 8 computation is backdated.
    assert replay.save_projection({
        "game_id": "0350ed4db31d4abc", "phase": "final",
        "as_of": datetime.now(UTC), "scheduled_kickoff": datetime(2026, 11, 7, 3, 15, tzinfo=UTC),
        "status": "insufficient_data", "status_reason": "fixture", "model_version": "fixture",
        "model_config_hash": "a" * 64, "training_data_hash": "b" * 64,
        "training_data_snapshot": [], "training_games": 0, "forecast": None,
    }, generated_at=datetime(2026, 11, 7, 1, tzinfo=UTC), source_quote_id=None) is None


def test_ambiguous_scores_are_not_synthesized_or_settled(stores):
    database, replay, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("INSERT INTO game_tracker.scores VALUES ('6bd531a9663a5324',28,29,true,'2026-11-07 13:00Z')")
        connection.commit()
    detail = run_replay(replay, team="TCU")
    assert detail["summary"]["ledger_rows"] == 118
    assert all(r["score_status"] == "ambiguous_score" for r in detail["ledger"])
    assert detail["summary"]["status"] == "ambiguous_matches"
    assert detail["summary"]["ambiguous_games"] == 1
    assert all(r["actual_home_score"] is None and not r["actual_completed"] for r in detail["ledger"])
    assert all(r["baseline_status"] in {"pending", "no_wager"} for r in detail["ledger"])
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM game_tracker.scores WHERE game_id='6bd531a9663a5324'")
        connection.commit()


def test_run_freezes_quotes_scores_and_excludes_boundary_quotes(stores):
    database, replay, _ = stores
    run_id = replay.create_run(created_by="cutoff-test", team="TCU")
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""INSERT INTO game_tracker.market_snapshots
            (game_id,bookmaker_key,snapshot_timestamp)
            VALUES ('0350ed4db31d4abc','fixture','2026-11-07 02:59Z'),
                   ('751ad8f2375a7fbf','fixture','2026-11-07 03:20Z')""")
        cursor.execute("UPDATE game_tracker.scores SET last_update=clock_timestamp()+interval '1 day' WHERE game_id='751ad8f2375a7fbf'")
        connection.commit()
    while claimed := replay.claim_run():
        replay.process_run(claimed)
    detail = replay.run_detail(run_id, limit=200)
    assert len(detail["ledger"]) == 118
    assert all(not r["actual_completed"] and r["score_status"] == "no_eligible_score" for r in detail["ledger"])
    newer = run_replay(replay, team="TCU")
    assert newer["summary"]["ledger_rows"] == 120
    assert all(r["quote_timestamp"] < datetime(2026, 11, 7, 3, 15, tzinfo=UTC) for r in newer["ledger"])
    empty = run_replay(replay, team="does-not-exist")
    assert empty["summary"]["status"] == "no_eligible_rows"
    assert empty["summary"]["reason"]
    with database.connection() as connection, connection.cursor() as cursor:
        with pytest.raises(psycopg2.errors.RaiseException, match="immutable"):
            cursor.execute("UPDATE market_intel.game_replay_ledger SET home_spread=0")
        connection.rollback()


def test_exact_utc_identity_and_ambiguous_schedule(stores):
    database, _, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO game_tracker.sports VALUES ('other_sport', NULL, NULL);
            INSERT INTO game_tracker.games (game_id,sport_key,home_team,away_team,commence_time)
            VALUES
            ('utc-a','americanfootball_ncaaf','Boundary Home','Boundary Away','2026-11-06 19:50-05'),
            ('utc-b','americanfootball_ncaaf','Boundary Home','Boundary Away','2026-11-07 00:55Z'),
            ('utc-prior','americanfootball_ncaaf','Boundary Home','Boundary Away','2026-11-06 23:55Z'),
            ('swapped','americanfootball_ncaaf','Boundary Away','Boundary Home','2026-11-07 00:55Z'),
            ('sport','other_sport','Boundary Home','Boundary Away','2026-11-07 00:55Z'),
            ('far-a','americanfootball_ncaaf','Distinct Home','Distinct Away','2026-11-07 01:00Z'),
            ('far-b','americanfootball_ncaaf','Distinct Home','Distinct Away','2026-11-07 18:00Z'),
            ('far-c','americanfootball_ncaaf','Distinct Home','Distinct Away','2026-11-08 02:00Z');
            SET TIME ZONE 'Pacific/Honolulu';
        """)
        cursor.execute("SELECT source_game_ids FROM market_intel.contest_source_mapping WHERE source_game_id='utc-a'")
        assert set(cursor.fetchone()[0]) == {"utc-a", "utc-b", "utc-prior"}
        cursor.execute("SELECT mapping_status FROM market_intel.contest_source_mapping WHERE source_game_id='far-a'")
        assert cursor.fetchone()[0] == "ambiguous_schedule"
        cursor.execute("SELECT count(*) FROM market_intel.gameday_intel WHERE home_team='Boundary Home'")
        assert cursor.fetchone()[0] == 2
        cursor.execute("SELECT count(*) FROM market_intel.gameday_intel_l3d WHERE home_team='Arizona Wildcats' AND away_team='TCU Horned Frogs'")
        assert cursor.fetchone()[0] == 60
        connection.rollback()


def test_capture_writes_and_injury_approval_deletion_cutoff(stores):
    database, replay, gameday = stores
    now = datetime.now(UTC)
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT commence_time FROM game_tracker.games WHERE game_id='future'")
        kickoff = cursor.fetchone()[0]
        cursor.execute("""INSERT INTO market_intel.game_team_embeddings(team_name)
            VALUES ('Arizona Wildcats') RETURNING team_id""")
        team_id = cursor.fetchone()[0]
        cursor.execute("""INSERT INTO market_intel.team_name_lookup
            VALUES ('Arizona',1,%s,'auto_accepted',%s)""", (team_id, now - timedelta(hours=1)))
        cursor.execute("""INSERT INTO market_intel.news_documents
            (logical_document_id,version,source_kind,content_storage_policy,processing_status)
            VALUES (gen_random_uuid(),1,'upload','user_authorized_upload','review_required')
            RETURNING document_id""")
        document_id = cursor.fetchone()[0]
        cursor.execute("""INSERT INTO market_intel.injury_signals
            (signal_id,document_id,document_version,player_name,team_name,game_link_status,
             affected_game_date,status_normalized,status_source_text,claim_state,confidence,
             confidence_rationale,evidence_quote,observed_at,extraction_version,review_status,
             reviewed_by,reviewed_at)
            VALUES (gen_random_uuid(),%s,1,'Fixture Player','Arizona','not_stated',%s,
                    'out','out','confirmed','high','fixture','fixture',%s,'fixture',
                    'approved','fixture',%s)""",
            (document_id, kickoff.date(), now - timedelta(hours=1), now - timedelta(minutes=30)))
        connection.commit()
    raw = gameday.load_game("future", as_of=now)
    assert len(raw["injuries"]) == 1
    assert gameday.load_game("future", as_of=now - timedelta(minutes=45))["injuries"] == []
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT market_intel.contest_injuries_at('Arizona Wildcats',%s,%s),
                   market_intel.contest_injuries_at('Arizona Wildcats',%s,%s)
        """, (kickoff, now, kickoff, now - timedelta(minutes=45)))
        current, earlier = cursor.fetchone()
        assert len(current) == 1 and earlier == []
        assert current[0]["player_status"] == "out"
        cursor.execute("""
            SELECT home_injury_sum FROM market_intel.gameday_intel_l3d
            WHERE game_id='future'
        """)
        assert len(cursor.fetchone()[0]) == 1
    projection = {
        "game_id": "future", "phase": "initial", "as_of": now, "scheduled_kickoff": kickoff,
        "status": "insufficient_data", "status_reason": "fixture", "model_version": "fixture",
        "model_config_hash": "a" * 64, "training_data_hash": "b" * 64,
        "training_data_snapshot": [], "training_games": 0, "forecast": None,
    }
    assert replay.save_projection(projection, generated_at=now, source_quote_id=None)
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("UPDATE game_tracker.games SET commence_time=commence_time+interval '30 minutes' WHERE game_id='future'")
        connection.commit()
    assert gameday.load_game("future", as_of=now)["game"]["commence_time"] == kickoff
    replay.record_capture_failure(raw["game"], phase="final", source_quote_id=None, error_category="fixture")
    detail = replay.game_detail("future")
    assert len(detail["projections"]) == 1
    assert len(detail["capture_failures"]) == 1
    with database.connection() as connection, connection.cursor() as cursor:
        with pytest.raises(psycopg2.errors.RaiseException, match="immutable"):
            cursor.execute("UPDATE market_intel.game_replay_projections SET model_version='changed'")
        connection.rollback()
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("UPDATE market_intel.news_documents SET processing_status='deleted',deleted_at=clock_timestamp() WHERE document_id=%s", (document_id,))
        connection.commit()
    assert gameday.load_game("future", as_of=datetime.now(UTC))["injuries"] == []
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT home_injuries FROM market_intel.gameday_intel WHERE game_id='future'")
        assert cursor.fetchone()[0] == []


def test_overnight_kentucky_tennessee_is_one_contest_with_next_day_actuals(stores):
    database, replay, gameday = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO game_tracker.games(game_id,sport_key,home_team,away_team,commence_time)
            VALUES
            ('overnight-early','americanfootball_ncaaf','Tennessee Volunteers','Kentucky Wildcats','2026-11-07 22:15Z'),
            ('overnight-odds','americanfootball_ncaaf','Tennessee Volunteers','Kentucky Wildcats','2026-11-07 23:15Z'),
            ('overnight-score','americanfootball_ncaaf','Tennessee Volunteers','Kentucky Wildcats','2026-11-07 23:20:36Z'),
            ('overnight-midnight','americanfootball_ncaaf','Tennessee Volunteers','Kentucky Wildcats','2026-11-08 00:00Z'),
            ('overnight-next-game','americanfootball_ncaaf','Tennessee Volunteers','Kentucky Wildcats','2026-11-10 00:00Z');
            INSERT INTO game_tracker.scores VALUES
            ('overnight-score',34,6,true,'2026-11-08 11:14:42Z');
            INSERT INTO game_tracker.market_snapshots
                (game_id,bookmaker_key,snapshot_timestamp,home_h2h_price,away_h2h_price)
            VALUES ('overnight-odds','fixture','2026-11-07 21:00Z',-150,130),
                   ('overnight-midnight','fixture','2026-11-07 23:30Z',-150,130);
            SET TIME ZONE 'America/New_York';
        """)
        cursor.execute("""
            SELECT source_game_ids,contest_date,commence_time,mapping_status,canonical_contest_id
            FROM market_intel.contest_source_mapping WHERE source_game_id='overnight-midnight'
        """)
        sources, date, kickoff, status, identity = cursor.fetchone()
        assert set(sources) == {
            "overnight-early", "overnight-odds", "overnight-score", "overnight-midnight",
        }
        assert date.isoformat() == "2026-11-07"
        assert kickoff == datetime(2026, 11, 7, 22, 15, tzinfo=UTC)
        assert status == "reconciled"
        cursor.execute("SET TIME ZONE 'Pacific/Honolulu'")
        cursor.execute("""
            SELECT canonical_contest_id FROM market_intel.contest_source_mapping
            WHERE source_game_id='overnight-midnight'
        """)
        assert cursor.fetchone()[0] == identity
        cursor.execute("""
            SELECT completed FROM market_intel.contest_scores_at('2026-11-08 01:00Z')
            WHERE %s=ANY(source_game_ids)
        """, ("overnight-score",))
        assert cursor.fetchone()[0] is False
        connection.commit()
    detail = run_replay(
        replay, team="Kentucky Wildcats",
        start_date=datetime(2026, 11, 7).date(), end_date=datetime(2026, 11, 7).date(),
    )
    assert detail["summary"]["ledger_rows"] == 2
    assert detail["summary"]["unique_games"] == 1
    assert detail["summary"]["strategy_summary"]["baseline"]["wins"] == 1
    assert all(row["actual_home_score"] == 34 and row["actual_away_score"] == 6
               for row in detail["ledger"])
    assert all(row["source_score_game_id"] == "overnight-score" for row in detail["ledger"])
    assert all(row["model_forecast"] is None for row in detail["ledger"])
    raw = gameday.load_game("future", as_of=datetime.now(UTC))
    assert sum(game["home_team"] == "Tennessee Volunteers"
               and game["away_team"] == "Kentucky Wildcats" for game in raw["history"]) == 1


def test_read_only_grants_cover_shared_views_and_score_function(stores):
    database, _, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            CREATE ROLE canonical_reader NOLOGIN;
            GRANT USAGE ON SCHEMA game_tracker,market_intel TO canonical_reader;
            GRANT SELECT ON ALL TABLES IN SCHEMA game_tracker,market_intel TO canonical_reader;
            GRANT EXECUTE ON FUNCTION market_intel.contest_scores_at(timestamptz) TO canonical_reader;
        """)
        connection.commit()

    class ReadDatabase(LocalDatabase):
        def connect(self):
            return psycopg2.connect(self.url, options="-c role=canonical_reader")

    reader = ReadDatabase(database.url)
    assert len(GameReplayRepository(reader).game_list(team="TCU")) == 1
    assert GameReplayRepository(reader).game_detail("751ad8f2375a7fbf")
    assert GamedaySqlRepository(reader).load_game("future", as_of=datetime.now(UTC))
    with reader.connection() as connection, connection.cursor() as cursor:
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cursor.execute("UPDATE game_tracker.games SET home_team='changed'")


def test_selected_game_replay_excludes_other_contests_and_resolves_source_alias(stores):
    _, replay, _ = stores
    for game_id in ("overnight-score", "overnight-early", "overnight-midnight"):
        detail = run_replay(replay, game_id=game_id)
        assert detail["settings"]["game_id"] == game_id
        assert detail["summary"]["unique_games"] == 1
        assert detail["summary"]["ledger_rows"] == 2
        assert all(row["source_score_game_id"] == "overnight-score" for row in detail["ledger"])
    filtered = run_replay(replay, game_id="overnight-score", bookmaker="missing-book")
    assert filtered["summary"]["ledger_rows"] == 0
    assert filtered["summary"]["status"] == "no_eligible_rows"


def test_hybrid_replay_reads_and_writes_with_pg8000(stores):
    database, _, _ = stores
    pg8000 = pytest.importorskip("pg8000.dbapi")
    parsed = urlsplit(database.url)

    class Pg8000Database:
        def connect(self):
            return pg8000.connect(
                user=unquote(parsed.username or ""),
                password=unquote(parsed.password or ""),
                host=parsed.hostname or "localhost",
                port=parsed.port or 5432,
                database=parsed.path.lstrip("/"),
            )

        @contextmanager
        def connection(self):
            connection = self.connect()
            try:
                yield connection
            finally:
                connection.close()

    replay = GameReplayRepository(Pg8000Database())
    detail = run_replay(replay, team="TCU")
    assert detail["summary"]["ledger_rows"] == 120
    assert detail["ledger"]
    assert all(row["forecast_origin"] in {"recorded", "reconstructed", "unavailable"}
               for row in detail["ledger"])
    snapshot_ids = {row["training_snapshot_id"] for row in detail["ledger"]}
    assert snapshot_ids and None not in snapshot_ids
    for snapshot_id in snapshot_ids:
        snapshot = replay.training_snapshot(detail["run_id"], snapshot_id)
        assert snapshot["data_vintage_policy"] in {
            "current_revision_backtest", "recorded_capture_snapshot",
        }
        if snapshot["data_vintage_policy"] == "current_revision_backtest":
            assert snapshot["training_games"] == len(snapshot["training_data_snapshot"])
    connection = replay.database.connect()
    cursor = connection.cursor()
    try:
        with pytest.raises(Exception, match="immutable"):
            cursor.execute(
                "UPDATE market_intel.game_replay_ledger SET home_spread=0 WHERE run_id=%s",
                (detail["run_id"],),
            )
    finally:
        cursor.close()
        connection.close()


def test_24_hour_window_resolves_georgia_ole_miss_and_exact_boundary(stores):
    database, replay, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO game_tracker.games(game_id,sport_key,home_team,away_team,commence_time)
            VALUES
            ('ole-early','americanfootball_ncaaf','Ole Miss Rebels','Georgia Bulldogs','2026-11-07 16:00Z'),
            ('ole-odds','americanfootball_ncaaf','Ole Miss Rebels','Georgia Bulldogs','2026-11-08 00:30Z'),
            ('ole-score','americanfootball_ncaaf','Ole Miss Rebels','Georgia Bulldogs','2026-11-08 00:44:23Z'),
            ('limit-a','americanfootball_ncaaf','Limit Home','Limit Away','2026-11-07 01:00Z'),
            ('limit-b','americanfootball_ncaaf','Limit Home','Limit Away','2026-11-08 01:00Z'),
            ('limit-separate','americanfootball_ncaaf','Limit Home','Limit Away','2026-11-09 01:00:01Z');
            INSERT INTO game_tracker.scores VALUES
                ('ole-score',7,42,true,'2026-11-08 12:29:40Z');
            INSERT INTO game_tracker.market_snapshots
                (game_id,bookmaker_key,snapshot_timestamp,home_h2h_price,away_h2h_price)
            VALUES ('ole-early','fixture','2026-11-07 15:00Z',130,-150),
                   ('ole-odds','fixture','2026-11-07 23:00Z',130,-150);
        """)
        cursor.execute("""
            SELECT home_score,away_score,mapping_status,source_game_ids
            FROM market_intel.contest_scores_at(statement_timestamp())
            WHERE home_team='Ole Miss Rebels'
        """)
        home, away, status, sources = cursor.fetchone()
        assert (home, away, status) == (7, 42, "reconciled")
        assert len(sources) == 3
        cursor.execute("""
            SELECT source_game_ids,mapping_status
            FROM market_intel.contest_source_mapping WHERE source_game_id='limit-a'
        """)
        assert cursor.fetchone() == (["limit-a", "limit-b"], "reconciled")
        cursor.execute("""
            SELECT source_game_ids FROM market_intel.contest_source_mapping
            WHERE source_game_id='limit-separate'
        """)
        assert cursor.fetchone()[0] == ["limit-separate"]
        connection.commit()
    detail = run_replay(replay, game_id="ole-score")
    assert detail["summary"]["ledger_rows"] == 2
    assert all(row["actual_home_score"] == 7 and row["actual_away_score"] == 42
               for row in detail["ledger"])
    assert all(row["quote_timestamp"] < datetime(2026, 11, 7, 16, tzinfo=UTC)
               for row in detail["ledger"])


def test_historical_what_if_generates_real_model_stakes_and_profit(stores):
    database, replay, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO game_tracker.games(game_id,sport_key,home_team,away_team,commence_time)
            SELECT 'what-if-history-'||n,'americanfootball_ncaaf','What If Home','What If Away',
                   '2026-01-01'::timestamptz+n*interval '2 days'
            FROM generate_series(1,80) n;
            INSERT INTO game_tracker.scores
            SELECT 'what-if-history-'||n,30,10,true,'2026-11-08'::timestamptz
            FROM generate_series(1,80) n;
            INSERT INTO game_tracker.games(game_id,sport_key,home_team,away_team,commence_time)
            VALUES ('what-if-target','americanfootball_ncaaf','What If Home','What If Away',
                    '2026-11-01 20:00Z');
            INSERT INTO game_tracker.scores VALUES
                ('what-if-target',35,14,true,'2026-11-08'::timestamptz);
            INSERT INTO game_tracker.market_snapshots
                (game_id,bookmaker_key,snapshot_timestamp,home_spread,away_spread,
                 home_spread_price,away_spread_price,home_h2h_price,away_h2h_price)
            VALUES ('what-if-target','fixture','2026-10-31 12:00Z',-3,3,-110,-110,-150,130),
                   ('what-if-target','fixture','2026-10-31 13:00Z',-3,3,-110,-110,-150,130);
        """)
        connection.commit()
    detail = run_replay(replay, game_id="what-if-target")
    model = detail["summary"]["strategy_summary"]["model"]
    assert model["wagers"] == model["settled"] == model["wins"] == 4
    assert model["stake_settled"] == 4
    assert model["profit_settled"] == pytest.approx(2 * (100 / 150 + 100 / 110))
    assert {row["forecast_origin"] for row in detail["ledger"]} == {"reconstructed"}
    assert all(row["projection_id"] is None for row in detail["ledger"])
    assert all(row["reconstructed_at"] > row["quote_timestamp"] for row in detail["ledger"])
    snapshot_ids = {row["training_snapshot_id"] for row in detail["ledger"]}
    assert len(snapshot_ids) == 1
    snapshot = replay.training_snapshot(detail["run_id"], snapshot_ids.pop())
    assert len(snapshot["training_data_snapshot"]) == 80
    assert all(row["game_id"] != "what-if-target" for row in snapshot["training_data_snapshot"])
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""
            SELECT count(*) FROM market_intel.game_replay_projections
            WHERE game_id='what-if-target'
        """)
        assert cursor.fetchone()[0] == 0
        cursor.execute("""
            SELECT jsonb_set(settings,'{mode}','"recorded_projections_only"'::jsonb)
            FROM market_intel.game_replay_runs WHERE run_id=%s
        """, (detail["run_id"],))
        old_settings = cursor.fetchone()[0]
        old_run = replay.create_run(created_by="legacy-test", game_id="what-if-target")
        cursor.execute("""
            UPDATE market_intel.game_replay_runs SET settings=%s::jsonb WHERE run_id=%s
        """, (json.dumps(old_settings), old_run))
        connection.commit()
    while claimed := replay.claim_run():
        replay.process_run(claimed)
    assert replay.run_detail(old_run)["summary"]["strategy_summary"]["model"]["wagers"] == 0


@pytest.fixture(scope="module")
def paper(stores):
    from market_intelligence.domain.plans import GameplanRepository
    database, _, _ = stores
    now = datetime.now(UTC)
    with database.connection() as connection, connection.cursor() as c:
        c.execute("INSERT INTO game_tracker.bookmakers VALUES ('planbook','Plan Book')")
        for n in range(100):
            kickoff = now - timedelta(days=200 - n)
            away = "Plan Away" if n % 2 else "Plan Result"
            c.execute("""INSERT INTO game_tracker.games
                (game_id,sport_key,home_team,away_team,commence_time)
                VALUES (%s,'americanfootball_ncaaf','Plan Home',%s,%s)""", (f"plan-history-{n}", away, kickoff))
            c.execute("INSERT INTO game_tracker.scores VALUES (%s,%s,%s,true,%s)",
                      (f"plan-history-{n}", 28 + n % 3, 14 + n % 4, kickoff + timedelta(hours=5)))
        for n in range(27):
            kickoff = now + timedelta(days=2 + 3 * n)
            c.execute("""INSERT INTO game_tracker.games
                (game_id,sport_key,home_team,away_team,commence_time)
                VALUES (%s,'americanfootball_ncaaf','Plan Home','Plan Away',%s)""",
                (f"plan-upcoming-{n:02}", kickoff))
        c.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            SELECT 'plan-source-split',sport_key,home_team,away_team,commence_time+interval '3 minutes'
            FROM game_tracker.games WHERE game_id='plan-upcoming-00'""")
        for source, book, age in (
            ("plan-upcoming-00", "fixture", 60), ("plan-source-split", "fixture", 5),
            ("plan-upcoming-00", "planbook", 10),
        ):
            c.execute("""INSERT INTO game_tracker.market_snapshots
                (game_id,bookmaker_key,snapshot_timestamp,home_spread,away_spread,
                 home_spread_price,away_spread_price,home_h2h_price,away_h2h_price)
                VALUES (%s,%s,%s,-3.5,3.5,-110,-105,-150,130)""",
                (source, book, now - timedelta(minutes=age)))
        # Exclude exact kickoff and post/as-yet-unobserved snapshots.
        c.execute("""INSERT INTO game_tracker.market_snapshots
            (game_id,bookmaker_key,snapshot_timestamp,home_h2h_price,away_h2h_price)
            SELECT game_id,'fixture',commence_time,-120,110 FROM game_tracker.games
            WHERE game_id='plan-upcoming-00'""")
        connection.commit()
    return database, GameplanRepository(database)


def paper_request(preview, **changes):
    from market_intelligence.domain.plans import SaveRequest
    from uuid import uuid4
    return SaveRequest(
        preview_id=preview["preview_id"],
        row_keys=changes.pop("row_keys", [r["key"] for r in preview["rows"] if r["model_pick"]]),
        name="Immutable paper", idempotency_key=changes.pop("idempotency_key", str(uuid4())), **changes,
    )


def test_gameplan_real_forecast_split_ids_latest_all_filters_and_pagination(paper):
    from market_intelligence.domain.plans import PreviewRequest
    _, store = paper
    first = store.preview(PreviewRequest(team="Plan Away", limit=10), "paper@example.com")
    assert first["pagination"]["total_contests"] == 27
    assert len(first["contests"]) == 10 and first["pagination"]["next_offset"] == 10
    pages = [first] + [store.preview(PreviewRequest(team="Plan Away", limit=10, offset=o), "paper@example.com") for o in (10, 20)]
    assert len({k for p in pages for k in p["contests"]}) == 27
    assert len(first["rows"]) == 4  # latest two bookmakers, two markets
    assert len(first["training_snapshots"]) == 1
    assert all(r["model_pick"] for r in first["rows"])
    split = next(r for r in first["rows"] if r["quote"]["bookmaker_key"] == "fixture")
    assert split["quote"]["source_game_id"] == "plan-source-split"
    contest = first["contests"][split["canonical_contest_id"]]
    assert contest["game"]["mapping_status"] == "reconciled"
    assert len(contest["game"]["source_game_ids"]) == 2
    assert contest["projection"]["forecast"]["home_margin"] > 0
    all_quotes = store.preview(PreviewRequest(team="Plan Away", limit=1, snapshot_mode="all"), "paper@example.com")
    assert len(all_quotes["rows"]) == 6
    stale = store.preview(PreviewRequest(team="Plan Away", limit=1, snapshot_mode="all",
                                       freshness="stale", bookmakers=["fixture"], market="moneyline"), "paper@example.com")
    assert len(stale["rows"]) == 1 and stale["rows"][0]["quote"]["source_game_id"] == "plan-upcoming-00"
    agreement = store.preview(PreviewRequest(team="Plan Away", limit=1, agreement="agreement"), "paper@example.com")
    assert all(r["agreement"] == "agreement" for r in agreement["rows"])
    old = datetime.fromisoformat(first["generated_at"]) - timedelta(minutes=30)
    historical = store.preview(PreviewRequest(team="Plan Away", limit=1, as_of=old), "paper@example.com")
    assert len(historical["rows"]) == 2
    assert historical["rows"][0]["quote"]["source_game_id"] == "plan-upcoming-00"
    projection = next(iter(historical["contests"].values()))["projection"]
    assert datetime.fromisoformat(projection["generated_at"]) > old
    assert datetime.fromisoformat(projection["training_cutoff"]) > old
    assert all(datetime.fromisoformat(r["score_last_update"]) <= datetime.fromisoformat(projection["training_cutoff"])
               for values in historical["training_snapshots"].values() for r in values)


def test_gameplan_save_freeze_ownership_versions_idempotency_concurrency_and_immutability(paper, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import HTTPException
    from market_intelligence.domain.plans import PreviewRequest
    database, store = paper
    preview = store.preview(PreviewRequest(team="Plan Away", limit=1), "paper@example.com")
    request = paper_request(preview)
    # Save MUST use persisted forecasts, never fit again or trust client predictions.
    monkeypatch.setattr("market_intelligence.domain.plans.build_projection", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refit")))
    with ThreadPoolExecutor(max_workers=2) as pool:
        plans = list(pool.map(lambda _: store.save(request, "paper@example.com"), range(2)))
    assert plans[0]["plan_id"] == plans[1]["plan_id"]
    plan = plans[0]
    assert plan["payload"]["rows"] == preview["rows"]
    assert plan["payload"]["contests"] == preview["contests"]
    assert plan["payload"]["training_snapshots"] == preview["training_snapshots"]
    assert plan["created_by"] == "paper@example.com"
    assert store.plans("paper@example.com", 25, 0)["total"] == 1
    assert store.plans("paper@example.com", 25, 0, team="plan home")["total"] == 1
    assert store.plans("paper@example.com", 25, 0, team="AWAY")["total"] == 1
    assert store.plans("paper@example.com", 25, 0, team="not a team")["total"] == 0
    assert store.plans("paper@example.com", 25, 0, team="%")["total"] == 0
    assert store.plans("other@example.com", 25, 0, team="plan")["total"] == 0
    changed = request.model_copy(update={"name": "Changed"})
    with pytest.raises(HTTPException) as error:
        store.save(changed, "paper@example.com")
    assert error.value.status_code == 409
    for action in (lambda: store.detail(plan["plan_id"], "other@example.com"),
                   lambda: store.save(request, "other@example.com")):
        with pytest.raises(HTTPException) as error:
            action()
        assert error.value.status_code == 404
    version = store.save(paper_request(preview, parent_plan_id=plan["plan_id"]), "paper@example.com")
    assert version["plan_id"] != plan["plan_id"] and version["parent_plan_id"] == plan["plan_id"]
    assert store.detail(plan["plan_id"], "paper@example.com") == plan
    for table, field, value in (("gameplans", "plan_id", plan["plan_id"]),
                                ("gameplan_previews", "preview_id", preview["preview_id"])):
        for statement in (f"UPDATE market_intel.{table} SET payload='{{}}'::jsonb WHERE {field}=%s",
                          f"DELETE FROM market_intel.{table} WHERE {field}=%s"):
            with database.connection() as connection, connection.cursor() as c:
                with pytest.raises(Exception, match="immutable"):
                    c.execute(statement, (value,))
                connection.rollback()
    results = store.detail(plan["plan_id"], "paper@example.com", results=True)
    assert results["result_summary"]["all"]["model_net"] is None
    assert all(r["model_actual"] == "pending" for r in results["payload"]["rows"])


def test_gameplan_comparison_snapshot_is_frozen_and_cannot_change_settlement(paper):
    from fastapi import HTTPException
    from market_intelligence.domain.plans import PreviewRequest

    _, store = paper
    owner = "snapshot-test@example.com"
    preview = store.preview(PreviewRequest(team="Plan Away", limit=1), owner)
    contest_id = next(iter(preview["contests"]))
    rows = preview["rows"]
    snapshot = {
        "contest_id": contest_id,
        "gi": {"prediction": {"home_points": 28, "away_points": 20},
               "moneyline": {"kind": "outcomes", "values": {"home": 0.6, "away": 0.4, "push": 0}},
               "spread": {row["key"]: None for row in rows}},
        "mi": {"prediction": {"home_points": 17, "away_points": 30},
               "moneyline": {"kind": "outcomes", "values": {"home": 0.3, "away": 0.7, "push": 0}},
               "spread": {row["key"]: {"kind": "outcomes", "values": {"home": 0.2, "away": 0.8, "push": 0}} for row in rows}},
        "mi_as_of": "2026-11-29T18:15:00Z",
    }
    request = paper_request(preview, comparison_snapshot=snapshot)
    plan = store.save(request, owner)
    saved = plan["payload"]["contests"][contest_id]
    assert saved["projection"] == preview["contests"][contest_id]["projection"]
    assert saved["comparison_snapshot"]["mi"]["prediction"] == snapshot["mi"]["prediction"]
    assert set(saved["comparison_snapshot"]["mi"]["spread"]) == {row["key"] for row in rows}
    assert plan["payload"]["rows"] == preview["rows"]
    assert store.save(request, owner)["plan_id"] == plan["plan_id"]
    assert store.detail(plan["plan_id"], owner, results=True)["payload"]["contests"][contest_id] == saved
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(preview, comparison_snapshot={**snapshot, "contest_id": "wrong"}), owner)
    assert error.value.status_code == 409
    invalid = {**snapshot, "mi": {**snapshot["mi"], "spread": {"unselected": None}}}
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(preview, comparison_snapshot=invalid), owner)
    assert error.value.status_code == 409


def test_gameplan_pg8000_and_authenticated_api_use_real_store(paper):
    import pg8000.dbapi
    from market_intelligence.domain.plans import GameplanRepository
    from test_gameplan import client
    database, _ = paper
    parsed = urlsplit(database.url)

    class Pg8000Database:
        @contextmanager
        def connection(self):
            connection = pg8000.dbapi.connect(
                user=unquote(parsed.username or ""), host=parsed.hostname,
                port=parsed.port, database=parsed.path.lstrip("/"),
                password=unquote(parsed.password or ""))
            try:
                yield connection
            finally:
                connection.close()

    store = GameplanRepository(Pg8000Database())
    api = client(store=store)
    headers = {"Authorization": "Bearer offline-test"}
    preview = api.post("/api/v1/gameplan/preview", json={"team": "Plan Away", "limit": 1}, headers=headers)
    assert preview.status_code == 200, preview.text
    request = paper_request(preview.json()).model_dump(mode="json")
    saved = api.post("/api/v1/gameplan/plans", json=request, headers=headers)
    assert saved.status_code == 201
    plan = saved.json()
    assert api.post("/api/v1/gameplan/plans", json=request, headers=headers).json()["plan_id"] == plan["plan_id"]
    detail = api.get(f'/api/v1/gameplan/plans/{plan["plan_id"]}', headers=headers)
    assert detail.status_code == 200 and detail.json()["payload"]["rows"] == plan["payload"]["rows"]
    results = api.get(f'/api/v1/gameplan/plans/{plan["plan_id"]}/results', headers=headers)
    assert results.status_code == 200 and results.json()["result_summary"]["all"]["model_net"] is None
    listed = api.get("/api/v1/gameplan/plans?name=Immutable&created_from=2020-01-01T00:00:00Z", headers=headers)
    assert listed.status_code == 200 and listed.json()["total"] == 1
    assert api.get("/api/v1/gameplan/plans?created_from=2020-01-01T00:00:00", headers=headers).status_code == 422
    foreign = client(email="analyst@example.com", store=store)
    # Principal-scoped preview ownership is checked even when an ID is known.
    request["preview_id"] = "00000000-0000-0000-0000-000000000000"
    request["idempotency_key"] += "-new"
    assert foreign.post("/api/v1/gameplan/plans", json=request, headers=headers).status_code == 404


def test_subscriber_real_store_preview_save_results_and_owner_isolation(paper):
    from fastapi.testclient import TestClient
    from market_intelligence.api import create_app
    from test_api import FakeRepository, make_settings

    database, store = paper

    class Accounts:
        def login(self, principal):
            return {"subscriber_id": principal.subject}

    client = TestClient(create_app(
        settings=make_settings(), repository=FakeRepository(),
        gameplan_repository=store, gameday_repository=GamedaySqlRepository(database),
        subscriber_repository=Accounts(),
        token_verifier=lambda token, _audience: {
            "sub": token, "email": "subscriber@example.com", "email_verified": True,
            "exp": int(datetime.now(UTC).timestamp()) + 3600,
        },
    ))
    headers = {"Authorization": "Bearer subscriber-one"}
    prefix = "/api/v1/subscribers/gameplan"
    games = client.get("/api/v1/subscribers/gameday/games", headers=headers)
    assert games.status_code == 200 and games.json()["items"]
    game_id = games.json()["items"][0]["game_id"]
    assert client.get(f"/api/v1/subscribers/gameday/games/{game_id}", headers=headers).status_code == 200
    preview = client.post(prefix + "/preview", headers=headers, json={"team": "Plan Away", "limit": 1})
    assert preview.status_code == 200 and preview.json()["rows"]
    body = {
        "preview_id": preview.json()["preview_id"],
        "row_keys": [row["key"] for row in preview.json()["rows"] if row["model_pick"]],
        "name": "Subscriber real-store test", "idempotency_key": "subscriber-real-store-test",
    }
    other = {"Authorization": "Bearer subscriber-two"}
    assert client.post(prefix + "/plans", headers=other, json=body).status_code == 404
    saved = client.post(prefix + "/plans", headers=headers, json=body)
    assert saved.status_code == 201, saved.text
    plan = saved.json()
    assert plan["created_by"] == "subscriber:subscriber-one"
    assert client.post(prefix + "/plans", headers=headers, json=body).json()["plan_id"] == plan["plan_id"]
    assert client.get(prefix + "/plans", headers=other).json()["items"] == []
    for suffix in ("", "/results"):
        path = prefix + f'/plans/{plan["plan_id"]}' + suffix
        assert client.get(path, headers=headers).status_code == 200
        assert client.get(path, headers=other).status_code == 404
    result = client.get(prefix + f'/plans/{plan["plan_id"]}/results', headers=headers).json()
    assert result["payload"]["rows"][0]["model_actual"] == "pending"
    assert result["result_summary"]["all"]["model_net"] is None
    assert client.get("/api/v1/gameday/games", headers=headers).status_code == 403


def test_split_services_share_sql_plans_without_sharing_repository_instances(paper):
    from contextlib import ExitStack
    from dataclasses import replace
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from market_intelligence.api import create_app
    from test_api import make_settings

    database, _ = paper
    settings = replace(make_settings(), database_url=database.url)

    class Accounts:
        active = True

        def login(self, principal):
            return {"subscriber_id": principal.subject} if self.active else None

    accounts = Accounts()

    def app(profile):
        return create_app(
            service=profile, settings=settings, subscriber_repository=accounts,
            token_verifier=lambda token, audience: {
                "sub": token, "email": "subscriber@example.com", "email_verified": True,
                "exp": int(datetime.now(UTC).timestamp()) + 3600,
            },
        )

    with ExitStack() as stack:
        gametime, gameplan, gamehut = [
            stack.enter_context(TestClient(app(profile)))
            for profile in ("gametime", "gameplan", "gamehut")
        ]
        for client in (gametime, gameplan, gamehut):
            assert client.get("/ready").status_code == 200
        one = {"Authorization": "Bearer split-one"}
        two = {"Authorization": "Bearer split-two"}
        prefix = "/api/v1/subscribers/gameplan"
        games = gametime.get("/api/v1/subscribers/gameday/games", headers=one)
        assert games.status_code == 200 and games.json()["items"]
        preview = gameplan.post(
            prefix + "/preview", headers=one, json={"team": "Plan Away", "limit": 1},
        )
        assert preview.status_code == 200 and preview.json()["rows"]
        body = {
            "preview_id": preview.json()["preview_id"],
            "row_keys": [row["key"] for row in preview.json()["rows"] if row["model_pick"]],
            "name": "Split SQL plan", "idempotency_key": str(uuid4()),
        }
        assert gameplan.post(prefix + "/plans", headers=two, json=body).status_code == 404
        saved = gameplan.post(prefix + "/plans", headers=one, json=body)
        assert saved.status_code == 201, saved.text
        plan_id = saved.json()["plan_id"]
        assert gameplan.post(prefix + "/plans", headers=one, json=body).json()["plan_id"] == plan_id
        listed = gamehut.get(prefix + "/plans", headers=one)
        assert any(plan["plan_id"] == plan_id for plan in listed.json()["items"])
        assert gamehut.get(prefix + "/plans", headers=two).json()["items"] == []
        for suffix in ("", "/results"):
            path = prefix + f"/plans/{plan_id}" + suffix
            result = gamehut.get(path, headers=one)
            assert result.status_code == 200
            assert result.json()["created_by"] == "subscriber:split-one"
            assert gamehut.get(path, headers=two).status_code == 404
        assert gameplan.app.state.database is not gamehut.app.state.database
        assert gameplan.app.state.gameplan_repository is not gamehut.app.state.gameplan_repository
        accounts.active = False
        assert gametime.get("/api/v1/subscribers/gameday/games", headers=one).status_code == 403
        assert gameplan.post(prefix + "/preview", headers=one, json={}).status_code == 403
        assert gamehut.get(prefix + "/plans", headers=one).status_code == 403


def test_playerintel_migration_ingestion_approval_publication_and_retry(stores):
    from dataclasses import replace
    from uuid import uuid4

    from fastapi.testclient import TestClient

    from market_intelligence.api import create_app
    from market_intelligence.services.playerintel.repository import PlayerintelRepository
    from market_intelligence.services.playerintel.ingestion import ingest_feed
    from market_intelligence.shared.public_sources import FeedItem
    from test_api import make_settings
    from test_injury_extraction import REPORT, sample_signal
    from test_playerintel import model

    database, _, _ = stores
    migration = (ROOT / "Sql/market_intel/011_playerintel.sql").read_text()
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute(migration)
        cursor.execute(migration)
        cursor.execute("SELECT count(*) FROM market_intel.injury_signals")
        original_count = cursor.fetchone()[0]
    store = PlayerintelRepository(database)
    url = f"https://collegefootballnews.com/fixture-{uuid4()}"
    items = [FeedItem(url, "Synthetic fixture report", REPORT)]
    client = model([sample_signal(confidence="low")])
    first = ingest_feed(store, client=client, model_name="fixture", fetcher=lambda _: items)
    assert first["processed"] == first["signals"] == 1
    assert ingest_feed(store, client=client, model_name="fixture", fetcher=lambda _: items)["skipped"] == 1
    assert client.models.generate_content.call_count == 1
    rows = store.list_injuries(player="Alex", team="Harvard", status="questionable", limit=100, offset=0)
    own = next(row for row in rows if row["source_url"] == url)
    assert own["approval"] == "automatic" and "low_confidence" in own["warnings"]
    assert own["evidence_quote"] in REPORT and own["approval_policy"] == "cfb-feed-auto-v1"
    assert "reviewed_by" not in own and "extracted_text" not in own

    # Conflicting approved reports are labeled; rejected reports do not conflict.
    second_url = url + "-other"
    other = model([sample_signal(status_normalized="out")])
    assert ingest_feed(store, client=other, model_name="fixture", fetcher=lambda _: [
        FeedItem(second_url, "Other synthetic fixture", REPORT),
    ])["processed"] == 1
    rows = store.list_injuries(player="Alex", team="Harvard", status=None, limit=100, offset=0)
    assert all(row["conflict"] for row in rows if row["source_url"] in (url, second_url))
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("""UPDATE market_intel.playerintel_signals SET review_status='rejected'
                          WHERE article_id=(SELECT article_id FROM market_intel.playerintel_articles
                                            WHERE source_url=%s)""", (second_url,))
        connection.commit()
    rows = store.list_injuries(player="Alex", team="Harvard", status=None, limit=100, offset=0)
    assert not next(row for row in rows if row["source_url"] == url)["conflict"]
    assert not any(row["source_url"] == second_url for row in rows)

    # Failure retries and stale-claim fencing; no long DB transaction around model calls.
    lease_url = url + "-lease"
    first_claim = store.claim(url=lease_url, title="Lease fixture", digest="a" * 64)
    assert first_claim is not None
    assert store.claim(url=lease_url, title="Lease fixture", digest="a" * 64) is None
    store.fail(*first_claim, "fixture_failure")
    second_claim = store.claim(url=lease_url, title="Lease fixture", digest="a" * 64)
    assert second_claim and second_claim != first_claim
    with pytest.raises(RuntimeError, match="superseded"):
        store.complete(*first_claim, [])
    store.complete(*second_claim, [])
    assert store.claim(url=lease_url, title="Lease fixture", digest="a" * 64) is None
    refreshed = store.claim(url=lease_url, title="Updated fixture", digest="b" * 64)
    assert refreshed is not None
    store.complete(*refreshed, [])

    with TestClient(create_app(
        service="playerintel", settings=replace(make_settings(), database_url=database.url),
    )) as api:
        assert api.get("/ready").status_code == 200
        response = api.get("/api/v1/playerintel/injuries?player=Alex&team=Harvard")
        assert response.status_code == 200
        assert any(row["source_url"] == url for row in response.json()["items"])
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM market_intel.injury_signals")
        assert cursor.fetchone()[0] == original_count

    # Cloud SQL's pg8000 cursor is not a context manager, unlike psycopg2.
    import pg8000.dbapi
    from market_intelligence.shared.injury_extraction import InjurySignalDraft

    parsed = urlsplit(database.url)

    class Pg8000Database:
        @contextmanager
        def connection(self):
            connection = pg8000.dbapi.connect(
                host=parsed.hostname, port=parsed.port,
                user=unquote(parsed.username), password=unquote(parsed.password),
                database=parsed.path.lstrip("/"),
            )
            try:
                yield connection
            finally:
                connection.close()

    cloud_driver_store = PlayerintelRepository(Pg8000Database())
    driver_claim = cloud_driver_store.claim(url=url + "-pg8000", title="Driver fixture", digest="c" * 64)
    assert driver_claim is not None
    cloud_driver_store.complete(*driver_claim, [InjurySignalDraft.from_mapping(sample_signal(), REPORT)])
    driver_rows = cloud_driver_store.list_injuries(player="Alex", team="Harvard", status=None, limit=100, offset=0)
    assert any(row["source_url"] == url + "-pg8000" for row in driver_rows)
    failed_claim = cloud_driver_store.claim(url=url + "-pg8000-failed", title="Failure fixture", digest="d" * 64)
    cloud_driver_store.fail(*failed_claim, "fixture_failure")
    assert cloud_driver_store.claim(url=url + "-pg8000-failed", title="Retry fixture", digest="d" * 64)


def test_askmike_registry_current_evidence_budget_and_sync_lock(stores):
    from concurrent.futures import ThreadPoolExecutor
    from uuid import uuid4

    import pg8000.dbapi
    from market_intelligence.services.playerintel.repository import PlayerintelRepository
    from market_intelligence.services.playerintel.rag_repository import PlayerintelRagRepository
    from market_intelligence.shared.injury_extraction import InjurySignalDraft
    from test_injury_extraction import REPORT, sample_signal

    database, _, _ = stores
    with database.connection() as connection, connection.cursor() as cursor:
        for name in ("011_playerintel.sql", "012_playerintel_rag.sql", "012_playerintel_rag.sql"):
            cursor.execute((ROOT / "Sql/market_intel" / name).read_text())
        connection.commit()
    parsed = urlsplit(database.url)

    class Pg8000Database:
        @contextmanager
        def connection(self):
            connection = pg8000.dbapi.connect(
                host=parsed.hostname, port=parsed.port,
                user=unquote(parsed.username), password=unquote(parsed.password),
                database=parsed.path.lstrip("/"),
            )
            try:
                yield connection
            finally:
                connection.close()

    for driver in (database, Pg8000Database()):
        corpus = f"projects/test/locations/test/ragCorpora/{uuid4()}"
        registry, articles = PlayerintelRagRepository(driver), PlayerintelRepository(driver)
        url = f"https://collegefootballnews.com/askmike-{uuid4()}"
        claim = articles.claim(url=url, title="askMike fixture", digest="a" * 64)
        articles.complete(*claim, [InjurySignalDraft.from_mapping(sample_signal(), REPORT)])
        item = next(row for row in registry.pending(corpus, 100) if row["source_url"] == url)
        signal_id = str(item["signal_id"])
        uri = f"gs://bucket/market-intel/playerintel/{signal_id}/v1/hash.txt"
        registry.stage(signal_id, corpus, uri)
        registry.stage(signal_id, corpus, uri)
        registry.indexed(signal_id, uri, f"{corpus}/ragFiles/file")
        # Exact normalized team, recent observation, compatible game date and current publication.
        eligible = registry.game_evidence(corpus, item["team_name"], "Other U", item["affected_game_date"])
        assert any(str(row["signal_id"]) == signal_id for row in eligible)
        assert registry.game_evidence(corpus, "Unrelated U", "Other U", item["affected_game_date"]) == []
        assert registry.game_evidence(corpus + "-wrong", item["team_name"], "Other U", item["affected_game_date"]) == []
        assert registry.game_evidence(corpus, item["team_name"], "Other U", datetime(2000, 1, 1).date()) == []
        with database.connection() as connection, connection.cursor() as cursor:
            cursor.execute("UPDATE market_intel.playerintel_signals SET review_status='rejected' WHERE signal_id=%s", (signal_id,))
            connection.commit()
        assert registry.game_evidence(corpus, item["team_name"], "Other U", item["affected_game_date"]) == []
        assert any(str(row["signal_id"]) == signal_id for row in registry.obsolete(corpus, 100))
        registry.forget(signal_id)
        with registry.sync_lock():
            with pytest.raises(RuntimeError, match="already running"):
                with PlayerintelRagRepository(database).sync_lock():
                    pass
        with registry.sync_lock():
            pass
        from market_intelligence.services.playerintel.ingestion import ingestion_lock
        with ingestion_lock(database):
            with pytest.raises(RuntimeError, match="already running"):
                with ingestion_lock(database):
                    pass
        with ingestion_lock(database):
            pass
        key = f"subscriber:{uuid4()}"
        with ThreadPoolExecutor(max_workers=4) as executor:
            allowed = list(executor.map(lambda _, registry=registry, key=key: registry.consume_budget(key), range(24)))
        assert sum(allowed) == 20
        with database.connection() as connection, connection.cursor() as cursor:
            cursor.execute("UPDATE market_intel.askmike_usage SET window_start=now()-interval '2 hours' WHERE subscriber_key=%s", (key,))
            connection.commit()
        assert registry.consume_budget(key) is True


def test_gameplan_no_wager_expiry_unknown_selection_and_explicit_limits(paper):
    from fastapi import HTTPException
    from market_intelligence.domain.plans import PreviewRequest
    from uuid import uuid4
    database, store = paper
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            VALUES ('plan-no-data','americanfootball_ncaaf','Plan Unknown','Plan Untrained',
                    clock_timestamp()+interval '2 days')""")
        c.execute("""INSERT INTO game_tracker.market_snapshots
            (game_id,bookmaker_key,snapshot_timestamp,home_h2h_price,away_h2h_price)
            VALUES ('plan-no-data','fixture',clock_timestamp()-interval '1 minute',-150,130)""")
        connection.commit()
    unavailable = store.preview(PreviewRequest(team="Plan Unknown"), "paper@example.com")
    assert len(unavailable["rows"]) == 2 and all(r["no_wager_reason"] for r in unavailable["rows"])
    assert unavailable["summary"]["all"]["model_stake"] == 0
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(unavailable, row_keys=[unavailable["rows"][0]["key"]]), "paper@example.com")
    assert error.value.status_code == 409
    good = store.preview(PreviewRequest(team="Plan Away", limit=1), "paper@example.com")
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(good, row_keys=["foreign-snapshot:1:moneyline"]), "paper@example.com")
    assert error.value.status_code == 409
    expired_id = str(uuid4())
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO market_intel.gameplan_previews
            (preview_id,created_by,expires_at,payload)
            SELECT %s,created_by,clock_timestamp()-interval '1 second',payload
            FROM market_intel.gameplan_previews WHERE preview_id=%s""", (expired_id, good["preview_id"]))
        connection.commit()
    request = paper_request(good).model_copy(update={"preview_id": expired_id})
    with pytest.raises(HTTPException) as error:
        store.save(request, "paper@example.com")
    assert error.value.status_code == 409 and "expired" in error.value.detail.lower()
    with pytest.raises(HTTPException) as error:
        store.preview(PreviewRequest(as_of=datetime.now(UTC) + timedelta(days=1)), "paper@example.com")
    assert error.value.status_code == 422
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO game_tracker.market_snapshots
            (game_id,bookmaker_key,snapshot_timestamp,home_h2h_price,away_h2h_price)
            SELECT 'plan-no-data','fixture',clock_timestamp()-n*interval '1 minute',-150,130
            FROM generate_series(2,2002) n""")
        connection.commit()
    with pytest.raises(HTTPException) as error:
        store.preview(PreviewRequest(team="Plan Unknown", snapshot_mode="all"), "paper@example.com")
    assert error.value.status_code == 413 and "2000" in error.value.detail
def test_gameplan_revalidation_changed_quote_grouping_and_snapshot_confirmation(paper):
    from fastapi import HTTPException
    from market_intelligence.domain.plans import PreviewRequest
    database, store = paper
    preview = store.preview(PreviewRequest(team="Plan Away", limit=1, snapshot_mode="all"), "paper@example.com")
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(preview), "paper@example.com")
    assert error.value.status_code == 409
    valid = store.save(paper_request(preview, confirm_all_snapshots=True), "paper@example.com")
    assert valid["payload"]["summary"]["all"]["model_stake"] == 6
    latest = store.preview(PreviewRequest(team="Plan Away", limit=1), "paper@example.com")
    snapshot = latest["rows"][0]["quote"]["snapshot_id"]
    with database.connection() as connection, connection.cursor() as c:
        c.execute("UPDATE game_tracker.market_snapshots SET home_h2h_price=-155 WHERE snapshot_id=%s", (snapshot,))
        connection.commit()
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(latest), "paper@example.com")
    assert error.value.status_code == 409 and "quote changed" in error.value.detail.lower()
    latest = store.preview(PreviewRequest(team="Plan Away", limit=1), "paper@example.com")
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            SELECT 'plan-new-source',sport_key,home_team,away_team,commence_time+interval '1 minute'
            FROM game_tracker.games WHERE game_id='plan-upcoming-00'""")
        connection.commit()
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(latest), "paper@example.com")
    assert error.value.status_code == 409 and "grouping" in error.value.detail.lower()


def test_gameplan_real_clock_kickoff_and_frozen_result_revision(paper, monkeypatch):
    from fastapi import HTTPException
    from market_intelligence.domain.plans import PreviewRequest, SaveRequest
    from uuid import uuid4
    database, store = paper
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            VALUES ('plan-result','americanfootball_ncaaf','Plan Home','Plan Result',clock_timestamp()+interval '5 seconds')""")
        c.execute("""INSERT INTO game_tracker.market_snapshots
            (game_id,bookmaker_key,snapshot_timestamp,home_spread,away_spread,
             home_spread_price,away_spread_price,home_h2h_price,away_h2h_price)
            VALUES ('plan-result','fixture',clock_timestamp()-interval '10 minutes',-3,3,-110,-110,-150,130)""")
        connection.commit()
    preview = store.preview(PreviewRequest(team="Plan Result", limit=1), "paper@example.com")
    request = paper_request(preview)
    plan = store.save(request, "paper@example.com")
    manual = SaveRequest(preview_id=preview["preview_id"], name="Manual sides", idempotency_key=str(uuid4()),
                         selections=[{"row_key": r["key"], "side": side}
                                     for r in preview["rows"] for side in ("home", "away")])
    manual_plan = store.save(manual, "paper@example.com")
    assert store.save(manual, "paper@example.com")["plan_id"] == manual_plan["plan_id"]
    assert manual_plan["payload"]["summary"]["all"]["wager_stake"] == 4
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""SELECT pg_sleep(GREATEST(0,extract(epoch FROM
            (commence_time-clock_timestamp())))+0.1) FROM game_tracker.games WHERE game_id='plan-result'""")
    in_progress = store.detail(plan["plan_id"], "paper@example.com", results=True)
    assert all(r["model_actual"] == "pending" and r["model_net"] is None for r in in_progress["payload"]["rows"])
    with database.connection() as connection, connection.cursor() as c:
        c.execute("INSERT INTO game_tracker.scores VALUES ('plan-result',21,14,true,clock_timestamp())")
        connection.commit()
    with pytest.raises(HTTPException) as error:
        store.save(paper_request(preview), "paper@example.com")
    assert error.value.status_code == 409 and "kickoff passed" in error.value.detail.lower()
    with database.connection() as connection, connection.cursor() as c:
        c.execute("UPDATE game_tracker.market_snapshots SET home_h2h_price=-900 WHERE game_id='plan-result'")
        connection.commit()
    # Retry a successful submission after kickoff returns its original immutable plan.
    assert store.save(request, "paper@example.com")["plan_id"] == plan["plan_id"]
    monkeypatch.setattr("market_intelligence.domain.plans.build_projection", lambda *a, **k: (_ for _ in ()).throw(AssertionError("refit")))
    results = store.detail(plan["plan_id"], "paper@example.com", results=True)
    manual_results = store.detail(manual_plan["plan_id"], "paper@example.com", results=True)
    for selected in manual_results["payload"]["rows"]:
        assert selected["wager_actual"] == ("win" if selected["wager_pick"] == "home" else "loss")
        assert selected["wager_price"] == selected["quote"][f'{selected["wager_pick"]}_{"h2h" if selected["market"] == "moneyline" else "spread"}_price']
    assert all(r["model_actual"] == "win" and r["model_comparison"] == "match" for r in results["payload"]["rows"])
    ml = next(r for r in results["payload"]["rows"] if r["market"] == "moneyline")
    assert ml["model_price"] == -150 and ml["model_net"] == str(Decimal(100) / Decimal(150))
    assert ml["result_provenance"]["source_score_game_id"] == "plan-result"
    with database.connection() as connection, connection.cursor() as c:
        c.execute("UPDATE game_tracker.scores SET home_score=14,away_score=21,last_update=clock_timestamp() WHERE game_id='plan-result'")
        connection.commit()
    revised = store.detail(plan["plan_id"], "paper@example.com", results=True)
    assert all(r["model_actual"] == "loss" and r["model_net"] == "-1" for r in revised["payload"]["rows"])
    assert store.detail(plan["plan_id"], "paper@example.com") == plan
    with database.connection() as connection, connection.cursor() as c:
        c.execute("UPDATE game_tracker.scores SET home_score=14,away_score=11,last_update=clock_timestamp() WHERE game_id='plan-result'")
        connection.commit()
    pushed = store.detail(plan["plan_id"], "paper@example.com", results=True)
    manual_pushed = store.detail(manual_plan["plan_id"], "paper@example.com", results=True)
    assert all(r["wager_actual"] == "push" and r["wager_net"] == "0"
               for r in manual_pushed["payload"]["rows"] if r["market"] == "spread")
    spread = next(r for r in pushed["payload"]["rows"] if r["market"] == "spread")
    assert spread["model_actual"] == "push" and spread["model_net"] == "0"
    assert spread["baseline_actual"] == "push" and spread["baseline_net"] == "0"
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            SELECT 'plan-result-remapped',sport_key,home_team,away_team,commence_time+interval '1 minute'
            FROM game_tracker.games WHERE game_id='plan-result'""")
        connection.commit()
    remapped = store.detail(plan["plan_id"], "paper@example.com", results=True)
    assert all(
        r["result_identity_method"] == "composite_teams_and_date_within_one_day"
        for r in remapped["payload"]["rows"]
    )
    assert all(r["model_actual"] != "unresolved" for r in remapped["payload"]["rows"])
    assert store.detail(plan["plan_id"], "paper@example.com") == plan
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""INSERT INTO game_tracker.games
            (game_id,sport_key,home_team,away_team,commence_time)
            SELECT 'plan-result-nearby-contest',sport_key,home_team,away_team,
                   commence_time+interval '25 hours'
            FROM game_tracker.games WHERE game_id='plan-result'""")
        connection.commit()
    ambiguous = store.detail(plan["plan_id"], "paper@example.com", results=True)
    assert all(
        r["model_actual"] == "unresolved"
        and r["model_net"] is None
        and "ambiguous" in r["actual_availability_reason"]
        for r in ambiguous["payload"]["rows"]
    )
    assert store.detail(plan["plan_id"], "paper@example.com") == plan


def test_gameplan_runtime_grants_need_no_source_write_permissions(paper):
    from market_intelligence.domain.plans import GameplanRepository, PreviewRequest
    database, _ = paper
    with database.connection() as connection, connection.cursor() as c:
        c.execute("""
            CREATE ROLE gameplan_fixture_writer NOLOGIN;
            GRANT USAGE ON SCHEMA game_tracker,market_intel TO gameplan_fixture_writer;
            GRANT SELECT ON market_intel.canonical_contests,
                market_intel.gameday_quote_history,market_intel.game_replay_projections,
                game_tracker.games,game_tracker.scores,game_tracker.market_snapshots
                TO gameplan_fixture_writer;
            GRANT SELECT,INSERT ON market_intel.gameplan_previews,market_intel.gameplans
                TO gameplan_fixture_writer;
            GRANT EXECUTE ON FUNCTION market_intel.contest_scores_at(timestamptz),
                market_intel.gameplan_lock_sources() TO gameplan_fixture_writer;
        """)
        connection.commit()

    class WriterDatabase:
        @contextmanager
        def connection(self):
            connection = psycopg2.connect(database.url, options="-c role=gameplan_fixture_writer")
            try:
                yield connection
            finally:
                connection.close()

    try:
        store = GameplanRepository(WriterDatabase())
        preview = store.preview(PreviewRequest(team="Plan Away", limit=1), "grant-test@example.com")
        plan = store.save(paper_request(preview), "grant-test@example.com")
        assert store.detail(plan["plan_id"], "grant-test@example.com")["payload"]["rows"] == preview["rows"]
        with WriterDatabase().connection() as connection, connection.cursor() as c:
            c.execute("SELECT has_table_privilege('game_tracker.games','UPDATE')")
            assert c.fetchone()[0] is False
            c.execute("SELECT has_table_privilege('market_intel.gameplans','DELETE')")
            assert c.fetchone()[0] is False
        with database.connection() as connection, connection.cursor() as c:
            c.execute("SELECT has_function_privilege('canonical_reader','market_intel.gameplan_lock_sources()','EXECUTE')")
            assert c.fetchone()[0] is False
    finally:
        with database.connection() as connection, connection.cursor() as c:
            c.execute("DROP OWNED BY gameplan_fixture_writer; DROP ROLE gameplan_fixture_writer")
            connection.commit()


def test_weekly_postgres_settles_multiple_units_for_win_loss_and_push(paper):
    from uuid import uuid4, UUID
    from market_intelligence.domain.game_replay import net_profit

    database, _ = paper
    owner = "weekly-settlements@example.com"
    portfolio, recommendation, approval = (str(uuid4()) for _ in range(3))
    kickoff = datetime.now(UTC) - timedelta(days=5)
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO market_intel.betting_agent_portfolios (portfolio_id,owner) VALUES (%s,%s)",
            (portfolio, owner),
        )
        cursor.execute(
            """INSERT INTO market_intel.betting_agent_recommendations
               (recommendation_id,portfolio_id,created_by,expires_at,idempotency_key,request_hash,payload,risk_model)
               VALUES (%s,%s,%s,%s,'settle-rec','hash','{}','{}')""",
            (recommendation, portfolio, owner, datetime.now(UTC)),
        )
        cursor.execute(
            """INSERT INTO market_intel.betting_agent_approvals
               (approval_id,portfolio_id,recommendation_id,created_by,idempotency_key,request_hash,payload)
               VALUES (%s,%s,%s,%s,'settle-approval','hash','{}')""",
            (approval, portfolio, recommendation, owner),
        )
        for i, (home, away, market, units) in enumerate(((21, 7, "moneyline", 3), (7, 21, "moneyline", 4), (7, 7, "spread", 5))):
            game_id = f"weekly-settlement-{i}"
            cursor.execute(
                """INSERT INTO game_tracker.games (game_id,sport_key,home_team,away_team,commence_time)
                   VALUES (%s,'americanfootball_ncaaf',%s,%s,%s)""",
                (game_id, f"Settlement Home {i}", f"Settlement Away {i}", kickoff),
            )
            cursor.execute(
                "INSERT INTO game_tracker.scores VALUES (%s,%s,%s,true,%s)",
                (game_id, home, away, kickoff + timedelta(hours=4)),
            )
            cursor.execute("SELECT canonical_contest_id FROM market_intel.contest_scores_at(%s) WHERE %s=ANY(source_game_ids)",
                           (datetime.now(UTC), game_id))
            contest_id = cursor.fetchone()[0]
            row_key = f"settlement-row-{i}"
            payload = {
                "row_key": row_key, "canonical_contest_id": contest_id,
                "kickoff": kickoff.isoformat(), "source_game_ids": [game_id],
                "home_team": f"Settlement Home {i}", "away_team": f"Settlement Away {i}",
                "market": market, "side": "home", "american_odds": -110,
                "home_spread": 0 if market == "spread" else None, "stake_units": units,
            }
            cursor.execute(
                """INSERT INTO market_intel.betting_agent_paper_bets
                   (bet_id,approval_id,recommendation_id,portfolio_id,row_key,canonical_contest_id,kickoff,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                (str(uuid4()), approval, recommendation, portfolio, row_key, contest_id, kickoff, json.dumps(payload)),
            )
        connection.commit()
    result = BettingAgentRepository(database).results(UUID(portfolio), owner)
    bets = {row["row_key"]: row for row in result["bets"]}
    assert [(bets[f"settlement-row-{i}"]["outcome"], Decimal(bets[f"settlement-row-{i}"]["net"])) for i in range(3)] == [
        ("win", net_profit(-110, "win") * 3), ("loss", Decimal(-4)), ("push", Decimal(0))
    ]
    assert Decimal(result["settled_net"]) == net_profit(-110, "win") * 3 - 4
    assert result["reserved_future_stake"] == 0


def test_weekly_concurrent_reservations_cannot_resize_frozen_approval(paper, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from uuid import UUID
    from fastapi import HTTPException
    from market_intelligence.services.core import betting_agent as agent
    from market_intelligence.domain.plans import PreviewRequest

    database, gameplan = paper
    owner = "weekly-concurrent@example.com"
    preview = gameplan.preview(PreviewRequest(team="Plan Away", limit=10), owner)
    rows = [r for r in preview["rows"] if r["market"] == "moneyline"]
    assert len(rows) == 2
    contest_id = rows[0]["canonical_contest_id"]
    preview["contests"] = {contest_id: preview["contests"][contest_id]}
    preview["contests"][contest_id]["projection"]["forecast"] = {"home_margin": 30.0}
    q = np.zeros((8, 8, 8, 6), dtype=np.float64)
    q[:, :, :, 5] = 1
    model = {
        "status": "promoted", "data_vintage_policy": DATA_VINTAGE_POLICY,
        "data_sha256": "a" * 64, "calibrator": {"status": "promoted", "residuals": [-2, 2] * 25},
        "q_policy": {"status": "research_only", "state_shape": [8, 8, 8],
                     "action_order": ACTION_ORDER, "q_values": q.tolist()},
    }
    original_gate = agent.gate_new_bets

    def limited_gate(*args, **kwargs):
        # Simulate an $8 available bankroll while exercising the actual gate.
        kwargs["bankroll"] = 8
        return original_gate(*args, **kwargs)

    monkeypatch.setattr(agent, "gate_new_bets", limited_gate)
    repository = BettingAgentRepository(database)
    recommendations = []
    for i, row in enumerate(rows):
        one = {**preview, "rows": [row]}
        recommendations.append(repository.recommend(
            one, owner=owner, request_hash=str(i), idempotency_key=f"concurrent-rec-{i}", model=model,
        ))
        assert recommendations[-1]["candidates"][0]["stake_units"] == 5
    barrier = Barrier(2)

    def approve(index):
        request = RecommendationApprovalRequest(
            row_keys=[rows[index]["key"]], idempotency_key=f"concurrent-approval-{index}",
            confirm_paper_only=True,
        )
        barrier.wait()
        try:
            return index, repository.approve(UUID(recommendations[index]["recommendation_id"]), request, owner=owner)
        except HTTPException as error:
            return index, error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, range(2)))
    winners = [(i, r) for i, r in results if isinstance(r, dict)]
    losers = [r for _, r in results if isinstance(r, HTTPException)]
    assert len(winners) == len(losers) == 1
    assert losers[0].status_code == 409
    index, approval = winners[0]
    assert approval["stakes"] == {rows[index]["key"]: 5}
    again = repository.approve(
        UUID(recommendations[index]["recommendation_id"]),
        RecommendationApprovalRequest(row_keys=[rows[index]["key"]],
                                      idempotency_key=f"concurrent-approval-{index}", confirm_paper_only=True),
        owner=owner,
    )
    assert again == approval
    state = repository.results(UUID(recommendations[0]["portfolio_id"]), owner)
    assert state["reserved_future_stake"] == 5
    assert state["available_bankroll"] == 95
    assert [b["stake_units"] for b in state["bets"]] == [5]
    second_owner = "weekly-idempotent-concurrent@example.com"
    rec = repository.recommend(
        {**preview, "rows": [rows[0]]}, owner=second_owner,
        request_hash="same-hash", idempotency_key="idempotent-rec", model=model,
    )
    request = RecommendationApprovalRequest(
        row_keys=[rows[0]["key"]], idempotency_key="idempotent-approval", confirm_paper_only=True,
    )
    duplicate_barrier = Barrier(2)

    def same_approval(_):
        duplicate_barrier.wait()
        return repository.approve(UUID(rec["recommendation_id"]), request, owner=second_owner)

    with ThreadPoolExecutor(max_workers=2) as pool:
        duplicates = list(pool.map(same_approval, range(2)))
    assert duplicates[0] == duplicates[1]
    state = repository.results(UUID(rec["portfolio_id"]), second_owner)
    assert state["reserved_future_stake"] == 5
    assert len(state["bets"]) == 1


def test_weekly_agent_atomic_manual_approval_rolling_reservation_and_settlement(paper, monkeypatch):
    from uuid import UUID

    from fastapi import HTTPException

    from market_intelligence.domain.plans import PreviewRequest

    database, gameplan = paper
    owner = "weekly-agent@example.com"
    preview = gameplan.preview(PreviewRequest(team="Plan Away", limit=10), owner)
    selected = next(
        row for row in preview["rows"]
        if row["quote"]["bookmaker_key"] == "fixture" and row["market"] == "moneyline"
    )
    canonical_id = selected["canonical_contest_id"]
    preview["rows"] = [selected]
    preview["contests"] = {canonical_id: preview["contests"][canonical_id]}
    preview["contests"][canonical_id]["projection"]["forecast"] = {
        "home_margin": 30.0, "home_points": 40.0, "away_points": 10.0,
    }

    q_values = np.zeros((8, 8, 8, 6), dtype=np.float64)
    q_values[7, 0, 0, 3] = 1.0
    model = {
        "model_version": "postgres-fixture", "status": "promoted",
        "reason": "fixture",
        "data_vintage_policy": DATA_VINTAGE_POLICY, "data_sha256": "a" * 64,
        "promotion_gates": {
            "calibration_passed": True, "at_least_200_heldout_rows": True,
            "at_least_12_heldout_weeks": True, "positive_rl_net_profit": True,
            "rl_beats_ev_allocator": True, "positive_week_block_lower_bound": True,
            "estimated_weekly_cvar_within_budget": True,
        },
        "calibrator": {
            "status": "promoted", "residuals": [-2.0, 2.0] * 25,
            "training": {"games": 300},
            "probability_metrics": {"moneyline_model": {"brier": 0.1}},
        },
        "q_policy": {"status": "research_only", "state_shape": [8, 8, 8],
                     "action_order": ACTION_ORDER, "q_values": q_values.tolist()},
    }
    repository = BettingAgentRepository(database)
    request_hash = "b" * 64
    first = repository.recommend(
        preview, owner=owner, request_hash=request_hash,
        idempotency_key="agent-recommend-one", model=model,
    )
    assert first["candidates"][0]["stake_units"] == 3
    assert first["candidates"][0]["risk_gate"] == "accepted"
    assert first["risk_window"]["limit"] == 30
    assert first["risk_window"]["limit_is_hard_max_loss"] is False
    assert repository.lookup(owner, "agent-recommend-one", request_hash) == first

    request = RecommendationApprovalRequest(
        row_keys=[selected["key"]], idempotency_key="agent-approve-one",
        confirm_paper_only=True,
    )
    approval = repository.approve(UUID(first["recommendation_id"]), request, owner=owner)
    assert approval["execution_status"] == "blocked"
    assert repository.approve(UUID(first["recommendation_id"]), request, owner=owner) == approval

    portfolio_id = UUID(first["portfolio_id"])
    results = repository.results(portfolio_id, owner)
    assert results["initial_bankroll"] == 100
    assert results["reserved_future_stake"] == 3
    assert results["available_bankroll"] == 97
    assert results["pending_count"] == 1

    duplicate = repository.recommend(
        preview, owner=owner, request_hash="c" * 64,
        idempotency_key="agent-recommend-two", model=model,
    )
    assert duplicate["candidates"][0]["stake_units"] == 3
    with pytest.raises(HTTPException) as duplicate_approval:
        repository.approve(
            UUID(duplicate["recommendation_id"]),
            RecommendationApprovalRequest(
                row_keys=[selected["key"]], idempotency_key="agent-approve-two",
                confirm_paper_only=True,
            ),
            owner=owner,
        )
    assert duplicate_approval.value.status_code == 409
    with database.connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*),count(DISTINCT row_key) FROM market_intel.betting_agent_paper_bets WHERE portfolio_id=%s",
            (str(portfolio_id),)
        )
        assert cursor.fetchone() == (1, 1)
        cursor.execute("SELECT kickoff FROM market_intel.betting_agent_paper_bets WHERE portfolio_id=%s", (str(portfolio_id),))
        kickoff = cursor.fetchone()[0]
        cursor.execute(
            """INSERT INTO game_tracker.scores
               (game_id,home_score,away_score,completed,last_update)
               VALUES ('plan-upcoming-00',40,10,true,%s)""",
            (kickoff + timedelta(hours=1),),
        )
        connection.commit()

    final_as_of = kickoff + timedelta(hours=2)
    monkeypatch.setattr(
        BettingAgentRepository, "_cursor_now",
        staticmethod(lambda _cursor: final_as_of),
    )
    settled = repository.results(portfolio_id, owner)
    assert settled["pending_count"] == 0
    assert settled["bets"][0]["outcome"] == "win"
    from market_intelligence.domain.game_replay import net_profit
    assert Decimal(settled["settled_net"]) == net_profit(settled["bets"][0]["american_odds"], "win") * 3
    assert settled["bets"][0]["score_provenance"]["mapping_status"] in {"exact", "reconciled"}
    with database.connection() as connection, connection.cursor() as cursor:
        with pytest.raises(psycopg2.Error, match="immutable"):
            cursor.execute(
                "UPDATE market_intel.betting_agent_paper_bets SET payload=payload WHERE portfolio_id=%s",
                (str(portfolio_id),),
            )
        connection.rollback()
