from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math

from fastapi.testclient import TestClient

from market_intelligence.api import create_app
from market_intelligence.shared.config import Settings
from market_intelligence.domain.gameday import (
    GamedaySqlRepository,
    _fit,
    _predict,
    _research_probability,
    _solve,
    american_decimal,
    build_gameday,
    scan_arbitrage,
)

UTC = timezone.utc


def test_research_probabilities_include_pushes_and_are_not_validated():
    result = _research_probability([-4, 0, 3, 5], 2, -2)
    assert result == {"home": 0.5, "away": 0.25, "push": 0.25}
    assert _research_probability([], 2, 0) is None


def test_gametime_research_probabilities_use_chronological_calibration_only():
    as_of = datetime(2026, 12, 1, tzinfo=UTC)
    history = game_history(800)
    raw = {"game": target_game(as_of + timedelta(days=1)), "history": history,
           "quotes": [quote("book", as_of, home_spread=-3.5)], "injuries": []}
    result = build_gameday(raw, as_of=as_of, budget=100)
    research = result["forecast"]["research_probability"]
    assert research["status"] == "research_only"
    assert research["calibration_games"] >= 100
    assert sum(research["moneyline"].values()) == 1
    cover = result["quotes"][0]["research_cover_probability"]
    assert abs(sum(cover.values()) - 1) < 1e-10
    assert "calibration_residuals" not in result["evaluation"]
    assert result["forecast"]["probability"] is None


def test_research_probabilities_abstain_without_enough_calibration_games():
    as_of = datetime(2025, 3, 10, 12, tzinfo=UTC)
    result = build_gameday(
        {"game": target_game(as_of + timedelta(days=1)), "history": game_history(60),
         "quotes": [quote("book", as_of, home_spread=-3)], "injuries": []},
        as_of=as_of, budget=100,
    )
    assert result["forecast"]["status"] == "available"
    assert "research_probability" not in result["forecast"]
    assert result["quotes"][0]["research_cover_probability"] is None


def test_sparse_ridge_fit_preserves_full_history_prediction():
    teams = [f"Team {index}" for index in range(200)]
    games = [
        {
            "home_team": teams[index % 200],
            "away_team": teams[(index * 7 + 1) % 200],
            "home_score": 21 + index % 24,
            "away_score": 10 + index % 20,
        }
        for index in range(5000)
    ]
    coefficients = _fit(games, teams)
    assert coefficients is not None
    prediction = _predict(games[0], teams, coefficients)
    assert prediction is not None
    assert math.isclose(prediction[0], 30.46228864468867, abs_tol=1e-9)
    assert math.isclose(prediction[1], 12.469881052281067, abs_tol=1e-9)


def test_solver_reports_singular_model_and_empty_training():
    assert _solve([[1.0, 1.0], [1.0, 1.0]], [1.0, 1.0]) is None
    assert _fit([], []) is None


def quote(book, observed, **values):
    return {
        "bookmaker_key": book,
        "bookmaker_title": book.title(),
        "snapshot_timestamp": observed,
        "home_spread": None,
        "home_spread_price": None,
        "away_spread": None,
        "away_spread_price": None,
        "home_h2h_price": None,
        "away_h2h_price": None,
        **values,
    }


def game_history(count=60):
    start = datetime(2025, 1, 1, 17, tzinfo=UTC)
    return [
        {
            "game_id": f"past-{index}",
            "commence_time": start + timedelta(days=index),
            "home_team": "Home U",
            "away_team": "Away U",
            "home_score": 28 + index % 4,
            "away_score": 17 + index % 3,
            "completed": True,
        }
        for index in range(count)
    ]


def target_game(kickoff):
    return {
        "game_id": "upcoming-1",
        "commence_time": kickoff,
        "sport": "americanfootball_ncaaf",
        "home_team": "Home U",
        "away_team": "Away U",
    }


def test_current_analysis_never_includes_quotes_at_or_after_conservative_cutoff():
    kickoff = datetime(2026, 11, 28, 16, tzinfo=UTC)
    as_of = kickoff + timedelta(hours=2)
    result = build_gameday({
        "game": target_game(kickoff),
        "history": game_history(),
        "quotes": [
            quote("before", kickoff - timedelta(seconds=1)),
            quote("at", kickoff),
            quote("after", kickoff + timedelta(minutes=1)),
        ],
        "injuries": [],
    }, as_of=as_of, budget=100)
    assert [item["bookmaker_key"] for item in result["quotes"]] == ["before"]
    assert any("not a frozen pregame forecast" in warning for warning in result["warnings"])


def test_american_odds_conversion_rejects_invalid_values():
    assert american_decimal(100) == 2
    assert american_decimal(-100) == 2
    assert american_decimal(250) == 3.5
    assert american_decimal(0) is None
    assert american_decimal(100.5) is None
    assert american_decimal(float("inf")) is None
    assert american_decimal(True) is None
    assert american_decimal(50) is None
    assert american_decimal(-50) is None


def test_moneyline_arbitrage_uses_distinct_books_and_hypothetical_allocations():
    observed = datetime(2025, 9, 1, tzinfo=UTC)
    same_book = quote("one", observed, home_h2h_price=120, away_h2h_price=120)
    assert scan_arbitrage([same_book], 100) == []
    separate_books = [
        quote("one", observed, home_h2h_price=120),
        quote("two", observed, away_h2h_price=120),
    ]
    candidate, = scan_arbitrage(separate_books, 100)
    assert candidate["market"] == "moneyline"
    assert candidate["executable"] is False
    assert abs(sum(leg["hypothetical_stake"] for leg in candidate["legs"]) - 100) < 0.02
    assert candidate["hypothetical_profit"] > 0

    assert [leg["bookmaker_key"] for leg in candidate["legs"]] == ["one", "two"]


def test_spread_scanner_requires_exact_opposite_lines_and_current_book_quote():
    observed = datetime(2025, 9, 1, tzinfo=UTC)
    unlike = quote(
        "one", observed, home_spread=-3.5, home_spread_price=110,
        away_spread=3.0, away_spread_price=110,
    )
    other = quote("two", observed, away_spread=3.0, away_spread_price=110)
    assert scan_arbitrage([unlike, other], 75) == []

    exact = quote(
        "one", observed, home_spread=-3.5, home_spread_price=110,
        away_spread=3.5, away_spread_price=110,
    )
    stale = quote(
        "one", observed - timedelta(minutes=5), home_spread=-10,
        home_spread_price=200, away_spread=10, away_spread_price=200,
    )
    other = quote("two", observed, away_spread=3.5, away_spread_price=110)
    candidates = scan_arbitrage([exact, stale, other], 75)
    spread, = [item for item in candidates if item["market"] == "spread"]
    assert spread["line"] == -3.5
    assert spread["quote_timestamp"] == observed
    assert "push" in spread["settlement_warning"].lower()


def test_invalid_budget_and_zero_odds_never_produce_arbitrage():
    observed = datetime(2025, 9, 1, tzinfo=UTC)
    invalid = quote("one", observed, home_h2h_price=0, away_h2h_price=0)
    assert scan_arbitrage([invalid], 100) == []
    for budget in (0, -1, math.inf, math.nan, 100001):
        try:
            scan_arbitrage([], budget)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid budget accepted: {budget!r}")


def test_gameday_excludes_future_asof_and_invalid_score_labels_and_marks_evaluation():
    as_of = datetime(2025, 3, 10, 12, tzinfo=UTC)
    kickoff = as_of + timedelta(days=30)
    history = game_history(60)
    history.extend([
        {
            "game_id": "not-yet-played",
            "commence_time": as_of + timedelta(days=1),
            "home_team": "Home U", "away_team": "Away U",
            "home_score": 999, "away_score": 0, "completed": True,
        },
        {
            "game_id": "negative",
            "commence_time": as_of - timedelta(days=1),
            "home_team": "Home U", "away_team": "Away U",
            "home_score": -1, "away_score": 0, "completed": True,
        },
        {
            "game_id": "incomplete",
            "commence_time": as_of - timedelta(days=2),
            "home_team": "Home U", "away_team": "Away U",
            "home_score": 45, "away_score": 2, "completed": False,
        },
    ])
    result = build_gameday(
        {"game": target_game(kickoff), "history": history, "quotes": [], "injuries": []},
        as_of=as_of, budget=100,
    )
    assert result["history"]["prior_games_used"] == 60
    assert result["forecast"]["status"] == "available"
    assert result["evaluation"]["available"] is True
    assert result["evaluation"]["margin"]["mae"] >= 0
    assert result["evaluation"]["calibration_from_utc_date"] > "2025-01-01"
    assert result["evaluation"]["heldout_games"] > 0
    assert result["evaluation"]["heldout_uncertainty"]["coverage_is_calibrated"] is False
    assert result["forecast"]["probability"] is None
    assert result["forecast"]["uncertainty"]["test_coverage_margin"] >= 0


def test_insufficient_data_is_explicit_and_injuries_do_not_change_forecast():
    as_of = datetime(2025, 3, 10, 12, tzinfo=UTC)
    game = target_game(as_of + timedelta(days=1))
    raw = {"game": game, "history": game_history(12), "quotes": [], "injuries": []}
    without_news = build_gameday(raw, as_of=as_of, budget=50)
    raw["injuries"] = [{
        "player_name": "A", "status_normalized": "out",
        "observed_at": as_of - timedelta(hours=1),
        "affected_game_date": game["commence_time"].date(),
        "review_status": "approved", "alias_review_status": "auto_accepted",
        "reviewed_at": as_of - timedelta(minutes=30),
        "alias_refreshed_at": as_of - timedelta(days=1),
        "document_is_current": True,
        "document_deleted_at": None,
        "document_processing_status": "indexed",
    }]
    with_news = build_gameday(raw, as_of=as_of, budget=50)
    assert without_news["forecast"]["status"] == "insufficient_data"
    assert with_news["forecast"]["status"] == "insufficient_data"
    assert with_news["injuries"][0]["player_name"] == "A"
    assert "numerical model adjustment" in with_news["injury_temporal_policy"]


def test_future_news_unaccepted_alias_wrong_date_and_future_odds_are_excluded():
    as_of = datetime(2025, 3, 10, 12, tzinfo=UTC)
    game = target_game(as_of + timedelta(days=3))
    good = {
        "signal_id": "good", "player_name": "Approved Player",
        "observed_at": as_of - timedelta(hours=2),
        "affected_game_date": game["commence_time"].date(),
        "review_status": "approved", "alias_review_status": "auto_accepted",
        "reviewed_at": as_of - timedelta(hours=1),
        "alias_refreshed_at": as_of - timedelta(days=1),
        "document_is_current": True,
        "document_deleted_at": None,
        "document_processing_status": "indexed",
    }
    news = [
        good,
        {**good, "signal_id": "future", "observed_at": as_of + timedelta(minutes=1)},
        {**good, "signal_id": "future-review", "reviewed_at": as_of + timedelta(minutes=1)},
        {**good, "signal_id": "future-publication", "report_published_at": as_of + timedelta(minutes=1)},
        {**good, "signal_id": "future-alias", "alias_refreshed_at": as_of + timedelta(minutes=1)},
        {**good, "signal_id": "pending", "review_status": "pending"},
        {**good, "signal_id": "pending-alias", "alias_review_status": "pending"},
        {**good, "signal_id": "deleted", "document_is_current": False},
        {**good, "signal_id": "deleting", "document_processing_status": "deleting"},
        {**good, "signal_id": "wrong-day", "affected_game_date": game["commence_time"].date() + timedelta(days=1)},
        {**good, "signal_id": "old-undated", "affected_game_date": None, "observed_at": as_of - timedelta(days=8)},
    ]
    old_quote = quote(
        "one", as_of - timedelta(hours=2), home_h2h_price=120, away_h2h_price=120,
    )
    newest_quote = quote(
        "one", as_of - timedelta(minutes=1), home_h2h_price=100, away_h2h_price=100,
    )
    future_quote = quote(
        "one", as_of + timedelta(minutes=1), home_h2h_price=300, away_h2h_price=300,
    )
    stale_quote = quote("two", as_of - timedelta(hours=7))
    invalid_quote = quote(
        "three", as_of - timedelta(minutes=2),
        home_spread=float("nan"), home_spread_price=float("inf"),
        home_h2h_price=float("nan"),
    )
    result = build_gameday(
        {
            "game": game, "history": [],
            "quotes": [old_quote, newest_quote, future_quote, stale_quote, invalid_quote],
            "injuries": news,
        },
        as_of=as_of, budget=40,
    )
    assert [item["signal_id"] for item in result["injuries"]] == ["good"]
    assert len(result["quotes"]) == 3
    latest = next(item for item in result["quotes"] if item["bookmaker_key"] == "one")
    stale = next(item for item in result["quotes"] if item["bookmaker_key"] == "two")
    assert latest["snapshot_timestamp"] == newest_quote["snapshot_timestamp"]
    assert latest["freshness"] == "fresh"
    assert stale["freshness"] == "stale_or_unknown"
    invalid_display = next(item for item in result["quotes"] if item["bookmaker_key"] == "three")
    assert invalid_display["home_spread"] is None
    assert invalid_display["home_spread_price"] is None
    assert result["arbitrage_candidates"] == []


class FakeGamedayRepository:
    def __init__(self):
        self.as_of = None

    def list_upcoming(self, *, as_of, limit, offset=0):
        self.as_of = as_of
        return [target_game(as_of + timedelta(days=3))]

    def load_game(self, game_id, *, as_of):
        self.as_of = as_of
        if game_id != "upcoming-1":
            return None
        return {
            "game": target_game(as_of + timedelta(days=3)),
            "history": [],
            "quotes": [],
            "injuries": [],
        }


class FakeSubmissionRepository:
    pass


def test_gameday_api_requires_auth_is_no_store_and_has_explicit_404():
    settings = Settings(
        project_id="test", region="us-central1", gemini_model="test",
        rag_corpus_resource_name="projects/test/locations/us-central1/ragCorpora/test",
        content_bucket="test-bucket",
        team_allowlist=frozenset({"analyst@example.com"}),
        oauth_client_id="test-client", cloud_sql_instance=None,
        database_name="test", database_user=None, database_url="postgresql://test",
        tasks_location="test", tasks_queue="test", task_target_url="https://test",
        task_oidc_audience="https://test", task_service_account="tasks@example.com",
    )
    gameday = FakeGamedayRepository()
    app = create_app(
        settings=settings, repository=FakeSubmissionRepository(), task_enqueuer=object(),
        gameday_repository=gameday,
        token_verifier=lambda token, audience: {
            "email": "analyst@example.com", "sub": "analyst", "email_verified": True,
        },
    )
    with TestClient(app) as client:
        unauthorized = client.get("/api/v1/gameday/games")
        assert unauthorized.status_code == 401
        headers = {"Authorization": "Bearer token"}
        response = client.get("/api/v1/gameday/games", headers=headers)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["next_offset"] is None
        assert response.json()["truncated"] is False
        assert client.get("/api/v1/gameday/games?as_of=2099-01-01T00:00:00Z", headers=headers).status_code == 422
        assert client.get("/api/v1/gameday/games?as_of=2020-01-01T00:00:00", headers=headers).status_code == 422
        detail = client.get("/api/v1/gameday/games/upcoming-1?budget=25", headers=headers)
        assert detail.status_code == 200
        assert detail.headers["cache-control"] == "no-store"
        assert detail.json()["forecast"]["status"] == "insufficient_data"
        missing = client.get("/api/v1/gameday/games/missing", headers=headers)
        assert missing.status_code == 404
        invalid = client.get("/api/v1/gameday/games/upcoming-1?budget=0", headers=headers)
        assert invalid.status_code == 422
        assert client.get(
            "/api/v1/gameday/games/upcoming-1?budget=NaN", headers=headers,
        ).status_code == 422
        class BrokenRepository:
            def list_upcoming(self, **_kwargs):
                raise RuntimeError("sensitive relation and connection detail")

            def load_game(self, **_kwargs):
                raise RuntimeError("sensitive relation and connection detail")

        app.state.gameday_repository = BrokenRepository()
        unavailable = client.get("/api/v1/gameday/games", headers=headers)
        assert unavailable.status_code == 503
        assert "sensitive" not in unavailable.text


def test_migration_has_point_in_time_controls_and_old_script_cannot_restore_bad_view():
    from pathlib import Path

    root = Path(__file__).parents[2]
    migration = (root / "Sql/market_intel/002_gameday_intel.sql").read_text()
    embedding = (root / "Sql/ncaa_entity_embedding.sql").read_text()
    game_labels = migration.split("DROP VIEW IF EXISTS market_intel.gameday_market_quotes;", 1)[0]
    market_quotes = migration.split("CREATE VIEW market_intel.gameday_market_quotes AS", 1)[1]
    assert "g.game_id" in migration
    assert "kickoff_utc" in migration
    assert "snapshot_timestamp <= statement_timestamp()" in migration
    assert "market_snapshots" not in game_labels
    assert "DISTINCT ON (m.game_id, m.bookmaker_key)" in market_quotes
    assert "i.observed_at <= statement_timestamp()" in migration
    assert "i.reviewed_at <= statement_timestamp()" in migration
    assert "a.refreshed_at <= statement_timestamp()" in migration
    assert "i.review_status = 'approved'" in migration
    assert "a.review_status = 'auto_accepted'" in migration
    assert "i.affected_game_date =" in migration
    assert "INTERVAL '7 days'" in migration
    assert "CREATE or REPLACE VIEW market_intel.gameday_intel" not in embedding


def test_database_reader_starts_consistent_read_only_transaction_without_driver_specific_api():
    class Cursor:
        def __init__(self):
            self.calls = []
            self.closed = False

        def execute(self, query, params=()):
            self.calls.append((query, params))

        def fetchall(self):
            return [("game", datetime(2025, 9, 1, tzinfo=UTC), "americanfootball_ncaaf", "H", "A")]

        def close(self):
            self.closed = True

    class Connection:
        def __init__(self):
            self.autocommit = False
            self.query_cursor = Cursor()
            self.rolled_back = False
            self.closed = False

        def cursor(self):
            return self.query_cursor

        def rollback(self):
            self.rolled_back = True

        def close(self):
            self.closed = True

    connection = Connection()

    class Database:
        def connect(self):
            return connection

    rows = GamedaySqlRepository(Database()).list_upcoming(
        as_of=datetime(2025, 8, 1, tzinfo=UTC), limit=10,
    )
    assert rows[0]["game_id"] == "game"
    assert connection.autocommit is True
    assert connection.query_cursor.calls[0][0] == "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY"
    assert connection.query_cursor.calls[1][0] == "SET LOCAL statement_timeout = '8s'"
    assert "LIMIT %s OFFSET %s" in connection.query_cursor.calls[2][0]
    assert connection.query_cursor.calls[2][1][-2:] == (10, 0)
    assert connection.rolled_back and connection.closed and connection.query_cursor.closed


def test_quote_history_is_bounded_pregame_and_uses_resolved_contest():
    as_of = datetime(2025, 8, 1, tzinfo=UTC)

    class Cursor:
        def __init__(self):
            self.calls = []

        def execute(self, query, params=()):
            assert query.count("%s") == len(params)
            self.calls.append((query, params))

        def fetchone(self):
            return ("canonical-game",)

        def fetchall(self):
            return [("book", "Book", as_of, -3.5, -110, 3.5, -110, -140, 120, 42)]

        def close(self):
            pass

    class Connection:
        autocommit = False

        def __init__(self):
            self.reader = Cursor()

        def cursor(self):
            return self.reader

        def rollback(self):
            pass

        def close(self):
            pass

    connection = Connection()

    class Database:
        def connect(self):
            return connection

    result = GamedaySqlRepository(Database()).quote_history("alias", as_of=as_of, now=as_of, limit=11, offset=20)
    assert result[0]["home_spread"] == -3.5
    query, params = connection.reader.calls[-1]
    assert "m.snapshot_timestamp < m.commence_time" in query
    assert "m.mapping_status IN ('exact', 'reconciled')" in query
    assert params == ("canonical-game", as_of, 11, 20)


def test_selected_game_queries_bind_every_placeholder_in_correct_order():
    as_of = datetime(2025, 8, 1, tzinfo=UTC)
    kickoff = as_of + timedelta(days=1)

    class Cursor:
        def __init__(self):
            self.injury_params = None

        def execute(self, query, params=()):
            assert query.count("%s") == len(params)
            if "FROM market_intel.injury_signals i" in query:
                assert "%s::timestamptz - INTERVAL '7 days'" in query
                assert "(%s::timestamptz AT TIME ZONE 'UTC')::date" in query
                self.injury_params = params

        def fetchone(self):
            return ("game", kickoff, "americanfootball_ncaaf", "H", "A")

        def fetchall(self):
            return []

        def close(self):
            pass

    class Connection:
        autocommit = False

        def __init__(self):
            self.reader = Cursor()

        def cursor(self):
            return self.reader

        def rollback(self):
            pass

        def close(self):
            pass

    connection = Connection()

    class Database:
        def connect(self):
            return connection

    result = GamedaySqlRepository(Database()).load_game("game", as_of=as_of)
    assert result["game"]["home_team"] == "H"
    assert connection.reader.injury_params == (as_of, "H", "A", as_of, as_of, as_of, kickoff, as_of)
