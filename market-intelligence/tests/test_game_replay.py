from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from market_intelligence.domain import game_replay as replay

UTC = timezone.utc


def game_data():
    now = datetime(2026, 11, 1, 16, tzinfo=UTC)
    kickoff = now + timedelta(hours=5)
    history = [
        {
            "game_id": f"history-{index}",
            "commence_time": now - timedelta(days=index + 1),
            "home_team": "Home" if index % 2 else "Away",
            "away_team": "Away" if index % 2 else "Home",
            "home_score": 24 + index,
            "away_score": 17,
            "completed": True,
            "score_last_update": now - timedelta(minutes=5),
        }
        for index in range(32)
    ]
    history.append({
        "game_id": "late-revision",
        "commence_time": now - timedelta(days=40),
        "home_team": "Home",
        "away_team": "Away",
        "home_score": 999,
        "away_score": 0,
        "completed": True,
        "score_last_update": now + timedelta(minutes=1),
    })
    history.append({
        "game_id": "future-game",
        "commence_time": kickoff,
        "home_team": "Home",
        "away_team": "Away",
        "home_score": 99,
        "away_score": 0,
        "completed": True,
        "score_last_update": now,
    })
    return now, {
        "game": {
            "game_id": "future",
            "commence_time": kickoff,
            "home_team": "Home",
            "away_team": "Away",
        },
        "history": history,
    }


def test_projection_has_reproducible_cutoff_snapshot_and_full_precision(monkeypatch):
    now, raw = game_data()
    monkeypatch.setattr(replay, "_evaluation", lambda history: {"available": True})
    monkeypatch.setattr(replay, "_fit", lambda history, teams: [1.0])
    monkeypatch.setattr(
        replay, "_predict", lambda game, teams, coefficients: (31.123456789, 27.987654321)
    )

    projection = replay.build_projection(raw, as_of=now, phase="initial")

    assert projection["status"] == "succeeded"
    assert projection["as_of"] == now
    assert projection["scheduled_kickoff"] == raw["game"]["commence_time"]
    assert projection["forecast"]["home_points"] == 31.123456789
    assert projection["forecast"]["home_margin"] == pytest.approx(3.135802468)
    assert "late-revision" not in {row["game_id"] for row in projection["training_data_snapshot"]}
    assert "future-game" not in {row["game_id"] for row in projection["training_data_snapshot"]}
    assert len(projection["training_data_hash"]) == 64
    assert all("evidence" not in row for row in projection["training_data_snapshot"])
    assert projection["data_vintage_policy"] == replay.POINT_IN_TIME_POLICY


def test_current_revision_reconstruction_uses_only_old_completed_contests(monkeypatch):
    quote_time = datetime(2026, 11, 1, 16, tzinfo=UTC)
    kickoff = quote_time + timedelta(days=1)
    history = [
        {
            "game_id": f"history-{index}",
            "commence_time": quote_time - timedelta(days=80 - index),
            "home_team": "Home",
            "away_team": "Away",
            "home_score": 30,
            "away_score": 10,
            "completed": True,
            "score_last_update": quote_time + timedelta(days=2),
        }
        for index in range(80)
    ]
    history.extend([
        {
            **history[-1],
            "game_id": "near-quote",
            "commence_time": quote_time - timedelta(hours=12),
        },
        {
            **history[-1],
            "game_id": "target",
            "commence_time": kickoff,
        },
    ])
    raw = {
        "game": {
            "game_id": "target",
            "commence_time": kickoff,
            "home_team": "Home",
            "away_team": "Away",
        },
        "history": history,
    }

    projection = replay.build_projection(
        raw,
        as_of=quote_time,
        phase="replay",
        data_vintage_policy=replay.CURRENT_REVISION_POLICY,
    )

    assert projection["status"] == "succeeded"
    ids = {row["game_id"] for row in projection["training_data_snapshot"]}
    assert "near-quote" not in ids
    assert "target" not in ids
    assert len(ids) == 80
    assert all(
        datetime.fromisoformat(row["score_last_update"]) > quote_time
        for row in projection["training_data_snapshot"]
    )
    assert projection["data_vintage_policy"] == replay.CURRENT_REVISION_POLICY
    assert projection["forecast"]["home_margin"] > 0

    quote = {
        "snapshot_id": 88,
        "bookmaker_key": "book",
        "snapshot_timestamp": quote_time,
        "home_spread": -3,
        "away_spread": 3,
        "home_spread_price": -110,
        "away_spread_price": -110,
        "home_h2h_price": -150,
        "away_h2h_price": 130,
    }
    game = {
        **raw["game"],
        "home_score": 28,
        "away_score": 17,
        "completed": True,
    }
    projection.update({
        "origin": "reconstructed",
        "reconstructed_at": quote_time + timedelta(days=100),
        "source_cutoff": quote_time,
    })
    rows = replay._ledger_row("run", game, quote, projection)["rows"]
    assert all(row["forecast_origin"] == "reconstructed" for row in rows)
    assert all(row["reconstructed_at"] > row["source_cutoff"] for row in rows)
    for row in rows:
        row.update(replay._settlement_fields(row))
    summary = replay.summarize_rows(rows)
    assert summary["model"]["wagers"] > 0
    expected_profit = Decimal(100) / Decimal(150) + Decimal(100) / Decimal(110)
    actual_profit = sum((Decimal(row["model_profit"]) for row in rows), Decimal(0))
    assert actual_profit == expected_profit
    assert summary["model"]["stake_settled"] == 2
    assert summary["model"]["profit_settled"] == pytest.approx(float(expected_profit))


def test_reconstruction_fit_cache_reuses_identical_training_vintages(monkeypatch):
    now, raw = game_data()
    counts = {"evaluation": 0, "fit": 0, "prediction": 0}

    def evaluation(history):
        counts["evaluation"] += 1
        return {"available": True}

    def fit(history, teams):
        counts["fit"] += 1
        return [1.0]

    def prediction(game, teams, coefficients):
        counts["prediction"] += 1
        return 30.0, 20.0

    monkeypatch.setattr(replay, "_evaluation", evaluation)
    monkeypatch.setattr(replay, "_fit", fit)
    monkeypatch.setattr(replay, "_predict", prediction)
    cache = {}
    first = replay.build_projection(
        raw,
        as_of=now,
        phase="replay",
        data_vintage_policy=replay.CURRENT_REVISION_POLICY,
        model_cache=cache,
    )
    second = replay.build_projection(
        raw,
        as_of=now + timedelta(seconds=1),
        phase="replay",
        data_vintage_policy=replay.CURRENT_REVISION_POLICY,
        model_cache=cache,
    )
    assert first["training_data_hash"] == second["training_data_hash"]
    assert counts == {"evaluation": 1, "fit": 1, "prediction": 1}


def test_recorded_projection_wins_and_late_recorded_projection_reconstructs(monkeypatch):
    now, raw = game_data()
    quote_time = now
    kickoff = raw["game"]["commence_time"]
    recorded = {
        "projection_id": 1,
        "status": "succeeded",
        "generated_at": quote_time - timedelta(minutes=1),
        "scheduled_kickoff": kickoff,
        "model_version": "recorded",
        "forecast": {"home_points": 20, "away_points": 10, "home_margin": 10},
    }
    selected = replay.select_replay_forecast(
        game=raw["game"],
        quote_timestamp=quote_time,
        recorded_projection=recorded,
        history=[],
        mode=replay.HYBRID_REPLAY_MODE,
    )
    assert selected["origin"] == "recorded"
    assert selected["model_version"] == "recorded"
    assert selected.get("reconstructed_at") is None

    late = {
        **recorded,
        "generated_at": quote_time + timedelta(seconds=1),
    }
    reconstructed_at = quote_time + timedelta(days=30)
    monkeypatch.setattr(replay, "_evaluation", lambda history: {"available": True})
    monkeypatch.setattr(replay, "_fit", lambda history, teams: [1.0])
    monkeypatch.setattr(replay, "_predict", lambda game, teams, coefficients: (30.0, 20.0))
    fallback = replay.select_replay_forecast(
        game=raw["game"],
        quote_timestamp=quote_time,
        recorded_projection=late,
        history=raw["history"],
        mode=replay.HYBRID_REPLAY_MODE,
        reconstructed_at=reconstructed_at,
    )
    assert fallback["origin"] == "reconstructed"
    assert fallback["status"] == "succeeded"
    assert fallback.get("projection_id") is None
    assert fallback["reconstructed_at"] == reconstructed_at
    assert fallback["source_cutoff"] == quote_time


def test_legacy_recorded_only_run_has_explicit_unavailable_reason():
    _, raw = game_data()
    forecast = replay.select_replay_forecast(
        game=raw["game"],
        quote_timestamp=datetime(2026, 11, 1, 16, tzinfo=UTC),
        recorded_projection=None,
        history=[],
        mode=replay.RECORDED_ONLY_MODE,
    )
    assert forecast["origin"] == "unavailable"
    assert forecast["status_reason"]
    assert forecast["data_vintage_policy"] == "unavailable"


def test_insufficient_data_is_explicit(monkeypatch):
    now, raw = game_data()
    raw["history"] = []
    monkeypatch.setattr(replay, "_evaluation", lambda history: {"available": False})

    projection = replay.build_projection(raw, as_of=now, phase="final")

    assert projection["status"] == "insufficient_data"
    assert projection["forecast"] is None
    assert projection["status_reason"]


@pytest.mark.parametrize(
    ("odds", "outcome", "profit"),
    [
        (150, "win", Decimal("1.5")),
        (-150, "win", Decimal(100) / Decimal(150)),
        (100, "loss", Decimal("-1")),
        (-110, "push", Decimal("0")),
    ],
)
def test_decimal_settlement_profit(odds, outcome, profit):
    assert replay.net_profit(odds, outcome) == profit


@pytest.mark.parametrize("odds", [None, 99, -99, 110.5, float("inf"), True, "NaN"])
def test_invalid_american_odds_are_not_settled(odds):
    assert replay.valid_american(odds) is None
    assert replay.net_profit(odds, "win") is None


def test_moneyline_tie_is_unresolved_and_spread_push_is_zero():
    assert replay.settle_moneyline("home", 21, 21) is None
    assert replay.net_profit(-110, "unresolved") is None
    assert replay.settle_spread(21, 24, 3) == "push"
    assert replay.net_profit(100, "push") == 0


def test_moneyline_favorite_requires_unique_valid_odds():
    assert replay.market_favorite({"home_h2h_price": -110, "away_h2h_price": 100}) == (
        "home",
        -110,
    )
    assert replay.market_favorite({"home_h2h_price": 100, "away_h2h_price": 100}) == (
        None,
        None,
    )
    assert replay.market_favorite({"home_h2h_price": -110, "away_h2h_price": None}) == (
        None,
        None,
    )


def test_model_spread_requires_opposite_lines_and_valid_selected_side_price():
    forecast = {"home_margin": 3.00000001}
    quote = {
        "home_spread": -3,
        "away_spread": 3,
        "home_spread_price": -105,
        "away_spread_price": -115,
        "home_h2h_price": -110,
        "away_h2h_price": 100,
    }
    assert replay.model_picks(forecast, quote)["spread_pick"] == "home"
    quote["away_spread"] = 2.5
    assert replay.model_picks(forecast, quote)["spread_pick"] is None
    quote["away_spread"] = 3
    quote["home_spread_price"] = 99
    assert replay.model_picks(forecast, quote)["spread_pick"] is None
    assert replay.model_picks({"home_margin": 0}, quote)["moneyline_pick"] is None
    assert replay.model_picks(None, quote)["moneyline_pick"] is None


def test_quote_only_uses_latest_projection_available_by_quote_time():
    kickoff = datetime(2026, 11, 1, 21, tzinfo=UTC)
    quote_time = kickoff - timedelta(hours=2)
    projections = [
        {
            "projection_id": 1,
            "status": "succeeded",
            "generated_at": quote_time - timedelta(minutes=2),
            "scheduled_kickoff": kickoff,
        },
        {
            "projection_id": 2,
            "status": "succeeded",
            "generated_at": quote_time + timedelta(seconds=1),
            "scheduled_kickoff": kickoff,
        },
        {
            "projection_id": 3,
            "status": "succeeded",
            "generated_at": kickoff,
            "scheduled_kickoff": kickoff,
        },
        {
            "projection_id": 4,
            "status": "succeeded",
            "generated_at": quote_time - timedelta(minutes=3),
            "scheduled_kickoff": kickoff + timedelta(days=1),
        },
    ]
    projections.append({
        "projection_id": 5, "status": "failed",
        "generated_at": quote_time - timedelta(seconds=1),
        "scheduled_kickoff": kickoff,
    })
    assert replay.latest_eligible_projection(
        projections, quote_timestamp=quote_time, scheduled_kickoff=kickoff
    )["projection_id"] == 1
    assert replay.latest_eligible_projection(
        projections[1:3], quote_timestamp=quote_time, scheduled_kickoff=kickoff
    ) is None


def test_market_probability_scores_only_two_sided_valid_moneylines_and_no_ties():
    rows = [
        {
            "market_type": "moneyline",
            "home_h2h_price": -110,
            "away_h2h_price": 100,
            "actual_completed": True,
            "actual_home_score": 24,
            "actual_away_score": 20,
        },
        {
            "market_type": "moneyline",
            "home_h2h_price": -110,
            "away_h2h_price": 100,
            "actual_completed": True,
            "actual_home_score": 20,
            "actual_away_score": 20,
        },
        {
            "market_type": "spread",
            "home_h2h_price": -110,
            "away_h2h_price": 100,
            "actual_completed": True,
            "actual_home_score": 24,
            "actual_away_score": 20,
        },
    ]
    score = replay.evaluate_market_probabilities(rows)
    assert score["matched_rows"] == 1
    assert score["brier"] is not None
    assert score["log_loss"] is not None


def test_ledger_keeps_each_market_row_and_settlement_denominators():
    now, raw = game_data()
    game = {**raw["game"], "home_score": 24, "away_score": 21, "completed": True}
    quote = {
        "snapshot_id": 42,
        "bookmaker_key": "book",
        "snapshot_timestamp": now,
        "home_spread": -3,
        "away_spread": 3,
        "home_spread_price": -110,
        "away_spread_price": -110,
        "home_h2h_price": -150,
        "away_h2h_price": 130,
    }
    projection = {
        "projection_id": 2,
        "model_version": replay.MODEL_VERSION,
        "model_config_hash": replay.MODEL_CONFIG_HASH,
        "training_data_hash": "0" * 64,
        "status": "succeeded",
        "forecast": {"home_points": 24.0, "away_points": 21.0, "home_margin": 3.0},
    }
    rows = replay._ledger_row("run", game, quote, projection)["rows"]
    assert [row["market_type"] for row in rows] == ["moneyline", "spread"]
    assert rows[0]["baseline_pick"] == "home"
    assert rows[1]["baseline_pick"] == "home@home_spread"
    for row in rows:
        row.update(replay._settlement_fields(row))
    summary = replay.summarize_rows(rows)
    assert summary["model"]["rows"] == 2
    assert summary["baseline"]["settled"] == 2
    assert summary["baseline"]["stake_settled"] == 2
    assert summary["baseline"]["profit_settled"] == pytest.approx(2 / 3)
    assert summary["baseline"]["roi_settled"] == pytest.approx(1 / 3)


class CaptureRepository:
    def __init__(self, candidate):
        self.candidate = candidate
        self.saved = []

    def capture_candidates(self, *, as_of, limit, final_window):
        return [self.candidate]

    def save_projection(self, projection, *, generated_at, source_quote_id):
        self.saved.append((projection, generated_at, source_quote_id))
        return (1, generated_at)


class CaptureSource:
    def __init__(self, raw):
        self.raw = raw

    def load_game(self, game_id, *, as_of):
        return self.raw


def test_capture_failure_is_audited_and_reported_to_scheduler():
    now, raw = game_data()

    class FailedCaptureRepository(CaptureRepository):
        def __init__(self, candidate):
            super().__init__(candidate)
            self.audits = []

        def fail_projection(self, *args, **kwargs):
            return None

        def record_capture_failure(self, *args, **kwargs):
            self.audits.append(kwargs)

    repository = FailedCaptureRepository({
        **raw["game"], "initial_done": False, "final_done": True,
        "latest_snapshot_id": None,
    })
    with pytest.raises(RuntimeError, match="Projection capture failed for 1 attempts"):
        replay.capture_tick(repository, CaptureSource(None), now=now)
    assert len(repository.audits) == 1
    assert repository.audits[0]["error_category"] == "projection_capture_failed"


def test_capture_does_not_backdate_and_final_capture_is_distinct(monkeypatch):
    now, raw = game_data()
    candidate = {
        **raw["game"],
        "latest_snapshot_id": 12,
        "initial_done": False,
        "final_done": False,
        "last_quote_id": None,
    }
    repository = CaptureRepository(candidate)
    monkeypatch.setattr(replay, "_evaluation", lambda history: {"available": False})
    captured = replay.capture_tick(repository, CaptureSource(raw), now=now, final_window=timedelta(minutes=10))
    assert captured == [candidate["game_id"], candidate["game_id"]]
    assert [item[0]["phase"] for item in repository.saved] == ["initial", "odds"]
    assert all(item[1] >= now for item in repository.saved)

    candidate["commence_time"] = now
    repository.saved.clear()
    assert replay.capture_tick(repository, CaptureSource(raw), now=now) == []
    assert repository.saved == []


def test_capture_reuses_one_forecast_for_all_due_phases(monkeypatch):
    now, raw = game_data()
    raw["game"]["commence_time"] = now + timedelta(minutes=5)
    candidate = {
        **raw["game"], "latest_snapshot_id": 12, "initial_done": False,
        "final_done": False, "last_quote_id": None,
    }
    repository = CaptureRepository(candidate)
    loads = []
    builds = []
    original_build = replay.build_projection

    class CountingSource(CaptureSource):
        def load_game(self, game_id, *, as_of):
            loads.append((game_id, as_of))
            return super().load_game(game_id, as_of=as_of)

    def counting_build(raw, *, as_of, phase):
        builds.append(phase)
        return original_build(raw, as_of=as_of, phase=phase)

    monkeypatch.setattr(replay, "build_projection", counting_build)
    captured = replay.capture_tick(repository, CountingSource(raw), now=now)
    assert len(loads) == len(builds) == 1
    assert captured == [candidate["game_id"]] * 3
    assert [item[0]["phase"] for item in repository.saved] == ["initial", "odds", "final"]
    assert [item[2] for item in repository.saved] == [None, 12, None]
    assert len({item[0]["training_data_hash"] for item in repository.saved}) == 1
    assert all(item[0]["forecast"] == repository.saved[0][0]["forecast"] for item in repository.saved)
    assert all(item[1] >= now for item in repository.saved)


def test_comparison_summary_has_matched_denominators_and_paired_rows():
    rows = [
        {
            "game_id": "g1",
            "market_type": "spread",
            "home_spread": -3,
            "model_forecast": {"home_points": 24.5, "away_points": 21},
            "actual_completed": True,
            "actual_home_score": 24,
            "actual_away_score": 20,
            "model_status": "win",
            "model_profit": "0.91",
            "baseline_status": "loss",
            "baseline_profit": "-1",
        }
    ]
    result = replay.comparison_summary(rows)
    assert result["model_margin_error"]["matched_rows"] == 1
    assert result["model_total_error"]["matched_rows"] == 1
    assert result["model_market_direction_agreement"]["matched_rows"] == 1
    assert result["paired_model_minus_baseline_profit"]["profit_difference"] == pytest.approx(1.91)
    assert result["exposure"]["unique_games"] == 1
    assert rows[0]["cumulative_model_profit"] == pytest.approx(0.91)


def test_migration_enforces_pre_kickoff_insert_and_idempotent_immutable_rows():
    sql = (
        Path(__file__).parents[2] / "Sql" / "market_intel" / "003_game_replay.sql"
    ).read_text()
    assert "CHECK (generated_at < scheduled_kickoff)" in sql
    assert "CHECK (quote_timestamp < scheduled_kickoff)" in sql
    assert "UNIQUE (run_id, snapshot_id, market_type)" in sql
    assert "game_replay_initial_once" in sql
    assert "game_replay_final_once" in sql
    assert "game_replay_odds_once" in sql
    assert "reject_game_replay_mutation" in sql
    assert "cursor_snapshot_id" in sql
    assert "game_replay_capture_failures" in sql
    hybrid_sql = (
        Path(__file__).parents[2] / "Sql" / "market_intel" / "006_hybrid_game_replay.sql"
    ).read_text()
    assert "forecast_origin" in hybrid_sql
    assert "reconstructed_at" in hybrid_sql
    assert "current_revision_backtest" in hybrid_sql
    assert "UPDATE market_intel.game_replay_ledger" not in hybrid_sql
    assert "DROP TRIGGER" not in hybrid_sql
    assert "CREATE TRIGGER game_replay_ledger_immutable" not in hybrid_sql
