from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import numpy as np
import pytest

import market_intelligence.services.core.betting_agent as betting_agent
from market_intelligence.api import create_app
from market_intelligence.services.core.betting_agent import (
    BettingAgentRepository,
    RecommendationApprovalRequest,
    _candidate_rows,
    _approval_request_hash,
)
from market_intelligence.domain.weekly_agent import (
    ACTION_ORDER, CONTEXTUAL_TS_STRATEGY_ID, DATA_VINTAGE_POLICY,
    train_contextual_ts,
)
from test_api import FakeRepository, make_settings

UTC = timezone.utc
NOW = datetime.now(UTC)


def promoted_model():
    q = np.zeros((8, 8, 8, 6)).tolist()
    q[7][0][0][1] = 1.0
    return {
        "model_version": "test-q-v1", "status": "promoted", "data_vintage_policy": DATA_VINTAGE_POLICY,
        "reason": "all tests passed", "data_sha256": "a" * 64,
        "promotion_gates": {
            "calibration_passed": True,
            "at_least_200_heldout_rows": True,
            "at_least_200_heldout_contests": True,
            "at_least_12_heldout_weeks": True,
            "positive_rl_net_profit": True,
            "rl_beats_ev_allocator": True,
            "positive_week_block_lower_bound": True,
            "estimated_weekly_cvar_within_budget": True,
        },
        "calibrator": {
            "status": "promoted", "residuals": [-2.0, 2.0] * 25,
            "training": {"games": 300},
            "probability_metrics": {"moneyline_model": {"brier": 0.1}},
        },
        "q_policy": {"status": "research_only", "state_shape": [8, 8, 8],
                     "action_order": ACTION_ORDER, "q_values": q},
    }


def preview_payload(filters=None):
    quote = {
        "snapshot_id": 25, "snapshot_timestamp": NOW - timedelta(minutes=5),
        "commence_time": NOW + timedelta(days=2),
        "quote_source_kickoff": NOW + timedelta(days=2),
        "canonical_contest_id": "contest-1", "bookmaker_key": "book-a",
        "home_h2h_price": -110, "away_h2h_price": 100,
        "home_spread": -3.5, "away_spread": 3.5,
        "home_spread_price": -110, "away_spread_price": -110,
    }
    game = {
        "canonical_contest_id": "contest-1", "game_id": "game-1",
        "sport_key": "americanfootball_ncaaf", "home_team": "Home", "away_team": "Away",
        "commence_time": NOW + timedelta(days=2), "source_game_ids": ["game-1"],
        "source_provenance": [], "mapping_status": "exact",
    }
    projection = {
        "status": "succeeded", "forecast": {"home_margin": 5.0, "home_points": 28, "away_points": 23},
        "data_vintage_policy": "point_in_time_score_updates", "training_data_hash": "b" * 64,
    }
    contests = {"contest-1": {"game": game, "projection": projection}}
    rows = []
    for market in ("moneyline", "spread"):
        rows.append({
            "key": f"contest-1:25:{market}", "canonical_contest_id": "contest-1",
            "market": market, "quote": quote, "freshness": "fresh",
            "baseline_pick": "home", "baseline_price": -150,
        })
    return {
        "preview_id": str(uuid4()), "created_by": "analyst@example.com",
        "filters": filters or {}, "contests": contests, "rows": rows,
    }


def test_candidate_generation_requires_promotion_and_fresh_canonical_quote():
    preview = preview_payload()
    model = promoted_model()
    rows = _candidate_rows(preview, model)
    assert len(rows) == 2
    assert sum(row["rl_action"] == "bet" for row in rows) == 1
    assert all(row["stake_units"] == 0 for row in rows)
    assert all(row["executable"] is False for row in rows)
    assert all(row["data_vintage_policy"] == "current_revision_backtest" for row in rows)
    assert all(row["forecast_origin"] == "point_in_time_score_updates" for row in rows)
    blocked = _candidate_rows(preview, {**model, "status": "research_only"})
    assert all(row["rl_action"] == "abstain" and row["expected_value"] is None for row in blocked)


def test_approval_schema_requires_explicit_paper_confirmation_and_unique_rows():
    base = {"row_keys": ["x"], "idempotency_key": "approve-123", "confirm_paper_only": False}
    with pytest.raises(ValueError):
        RecommendationApprovalRequest(**base)
    with pytest.raises(ValueError):
        RecommendationApprovalRequest(**{**base, "row_keys": ["x", "x"], "confirm_paper_only": True})
    request = RecommendationApprovalRequest(**{**base, "confirm_paper_only": True})
    assert request.confirm_paper_only
    assert _approval_request_hash(uuid4(), request) != _approval_request_hash(uuid4(), request)


class Store:
    def __init__(self):
        self.payload = preview_payload()
        self.last_model = promoted_model()
        self.approved = None

    def model(self):
        return self.last_model

    def lookup(self, owner, key, request_hash):
        return None

    def recommend(self, preview, *, owner, request_hash, idempotency_key, model):
        assert preview["filters"]["snapshot_mode"] == "latest"
        assert preview["filters"]["freshness"] == "fresh"
        assert preview["filters"]["as_of"]
        end = datetime.fromisoformat(preview["filters"]["kickoff_to"])
        start = datetime.fromisoformat(preview["filters"]["kickoff_from"])
        assert end - start <= timedelta(days=7)
        candidates = _candidate_rows(preview, model)
        return {
            "recommendation_id": str(uuid4()), "portfolio_id": str(uuid4()),
            "created_by": owner, "created_at": NOW, "expires_at": NOW + timedelta(minutes=15),
            "status": "ready_for_manual_paper_review",
            "filters": preview["filters"], "model": {
                "model_version": model["model_version"], "status": "promoted",
                "reason": "passed", "data_vintage_policy": DATA_VINTAGE_POLICY,
                "data_sha256": model["data_sha256"], "training": {},
                "probability_metrics": {}, "promotion_gates": model["promotion_gates"],
                "week_block_uncertainty": {},
            },
            "source_contests": preview["contests"],
            "risk_window": {"limit": 30, "limit_is_hard_max_loss": False},
            "risk_snapshot": {"estimated_portfolio_risk": None},
            "candidates": candidates, "manual_paper_approval_required": True,
            "real_execution_enabled": False, "notice": "paper only",
        }

    def _stored_recommendation(self, rid, owner):
        raise HTTPException(404, "Recommendation not found.")

    def approve(self, rid, request, *, owner):
        self.approved = request
        return {
            "approval_id": str(uuid4()), "recommendation_id": str(rid),
            "portfolio_id": str(uuid4()), "created_by": owner, "created_at": NOW,
            "row_keys": request.row_keys, "risk_snapshot": {}, "execution_status": "blocked",
            "notice": "paper only",
        }

    def results(self, portfolio, owner):
        raise HTTPException(404, "Portfolio not found.")


class Gameplan:
    def preview(self, body, owner):
        assert body.limit <= 25
        return preview_payload(body.model_dump(mode="json"))


def api(email="analyst@example.com", store=None):
    return TestClient(create_app(
        settings=make_settings(), repository=FakeRepository(),
        betting_agent_repository=store or Store(), gameplan_repository=Gameplan(),
        token_verifier=lambda *_: {"email": email, "email_verified": True, "sub": "principal"},
    ))


def test_authenticated_routes_typed_schemas_and_no_store():
    response = api().get("/api/v1/betting-agent/model")
    assert response.status_code == 401
    assert api("outsider@example.com").get(
        "/api/v1/betting-agent/model", headers={"Authorization": "Bearer agent-test-token"}
    ).status_code == 403
    response = api().get("/api/v1/betting-agent/model", headers={"Authorization": "Bearer agent-test-token"})
    assert response.status_code == 200
    assert response.json()["execution_provider"] == "unset"
    assert response.json()["real_execution_enabled"] is False
    assert response.json()["strategy_id"] == "q_learning"
    assert response.headers["cache-control"] == "no-store"
    response = api().post("/api/v1/betting-agent/recommendations", json={
        "idempotency_key": "recommend-123",
    }, headers={"Authorization": "Bearer agent-test-token"})
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["status"] == "ready_for_manual_paper_review"
    assert payload["manual_paper_approval_required"] is True
    assert payload["real_execution_enabled"] is False
    assert payload["model"]["strategy_id"] == "q_learning"
    assert len(payload["candidates"]) == 2
    assert all(row["strategy_id"] == "q_learning" for row in payload["candidates"])
    assert payload["source_contests"]["contest-1"]["game"]["source_game_ids"] == ["game-1"]
    assert api().get("/openapi.json").json()["paths"]["/api/v1/betting-agent/model"]


def test_approve_requires_confirmed_paper_intent_and_auth():
    store = Store()
    client = api(store=store)
    assert client.post(
        f"/api/v1/betting-agent/recommendations/{uuid4()}/approve",
        json={"row_keys": ["x"], "idempotency_key": "approve-123", "confirm_paper_only": False},
        headers={"Authorization": "Bearer agent-test-token"},
    ).status_code == 422
    response = client.post(
        f"/api/v1/betting-agent/recommendations/{uuid4()}/approve",
        json={"row_keys": ["x"], "idempotency_key": "approve-123", "confirm_paper_only": True},
        headers={"Authorization": "Bearer agent-test-token"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["execution_status"] == "blocked"
    assert client.get(
        f"/api/v1/betting-agent/portfolios/{uuid4()}/results",
        headers={"Authorization": "Bearer agent-test-token"},
    ).status_code == 404


def test_unset_model_is_explicitly_blocked_without_fallback():
    repository = BettingAgentRepository(object(), model_path=None)
    result = repository.model()
    assert result["status"] == "blocked"
    assert "unset" in result["reason"]


def test_model_loader_rejects_promoted_artifact_missing_required_gate(monkeypatch):
    artifact = promoted_model()
    artifact["promotion_gates"].pop("at_least_12_heldout_weeks")
    raw = json.dumps(artifact).encode()
    monkeypatch.setattr(betting_agent.Path, "read_bytes", lambda _path: raw)

    result = BettingAgentRepository(object(), model_path="artifact.json").model()

    assert result["status"] == "blocked"
    assert "invalid or unavailable" in result["reason"]


def test_model_loader_rejects_legacy_action_metadata(monkeypatch):
    artifact = promoted_model()
    artifact["q_policy"]["action_order"] = ["abstain", "one_unit"]
    monkeypatch.setattr(betting_agent.Path, "read_bytes", lambda _path: json.dumps(artifact).encode())
    assert BettingAgentRepository(object(), model_path="legacy.json").model()["status"] == "blocked"
    assert all(row["rl_action"] == "abstain" for row in _candidate_rows(preview_payload(), artifact))


def test_configured_contextual_ts_fails_closed_without_falling_back_to_q(monkeypatch):
    artifact = promoted_model()
    artifact["contextual_ts_policy"] = train_contextual_ts([], seed=42)
    monkeypatch.setenv("BETTING_AGENT_STRATEGY", CONTEXTUAL_TS_STRATEGY_ID)
    monkeypatch.setattr(betting_agent.Path, "read_bytes", lambda _path: json.dumps(artifact).encode())

    model = BettingAgentRepository(object(), model_path="artifact.json").model()
    rows = _candidate_rows(preview_payload(), model)

    assert model["active_strategy_id"] == CONTEXTUAL_TS_STRATEGY_ID
    assert model["status"] == "research_only"
    assert all(row["strategy_id"] == CONTEXTUAL_TS_STRATEGY_ID for row in rows)
    assert all(row["rl_action"] == "abstain" for row in rows)
    assert all(row["reason"] == "strategy_research_only" for row in rows)


def test_configured_contextual_ts_rejects_incompatible_artifact_without_fallback(monkeypatch):
    artifact = promoted_model()
    artifact["contextual_ts_policy"] = {"strategy_id": CONTEXTUAL_TS_STRATEGY_ID}
    monkeypatch.setenv("BETTING_AGENT_STRATEGY", CONTEXTUAL_TS_STRATEGY_ID)
    monkeypatch.setattr(betting_agent.Path, "read_bytes", lambda _path: json.dumps(artifact).encode())

    model = BettingAgentRepository(object(), model_path="bad-artifact.json").model()
    rows = _candidate_rows(preview_payload(), model)

    assert model["status"] == "blocked"
    assert model["active_strategy_id"] == CONTEXTUAL_TS_STRATEGY_ID
    assert all(row["rl_action"] == "abstain" for row in rows)
    assert all(row["reason"] == "strategy_artifact_incompatible" for row in rows)


@pytest.mark.parametrize(("home", "away", "outcome", "expected"), [
    (21, 7, "win", (Decimal(100) / Decimal(110)) * 3),
    (7, 21, "loss", Decimal(-3)),
    (7, 7, "push", Decimal(0)),
])
def test_settlement_multiplies_decimal_unit_profit(home, away, outcome, expected):
    kickoff = NOW - timedelta(hours=2)
    bet = {"kickoff": kickoff, "source_game_ids": ["game-1"], "stake_units": 3,
           "market": "spread", "home_spread": 0, "side": "home", "american_odds": -110}
    score = {"completed": True, "mapping_status": "exact", "source_game_ids": ["game-1"],
             "home_score": home, "away_score": away}
    result = BettingAgentRepository._settle(bet, score, NOW)
    assert result["outcome"] == outcome
    assert Decimal(result["net"]) == expected


def test_approval_rejects_client_quantity_override():
    with pytest.raises(ValueError):
        RecommendationApprovalRequest(row_keys=["x"], idempotency_key="approve-123",
                                      confirm_paper_only=True, stake_units=5)


def test_future_final_score_revision_does_not_settle_before_kickoff():
    kickoff = NOW + timedelta(hours=2)
    bet = {
        "kickoff": kickoff, "source_game_ids": ["game-1"],
        "market": "moneyline", "side": "home", "american_odds": -110,
    }
    score = {
        "completed": True, "mapping_status": "exact",
        "source_game_ids": ["game-1"], "home_score": 21, "away_score": 7,
    }

    result = BettingAgentRepository._settle(bet, score, NOW)

    assert result["outcome"] == "pending"
    assert result["net"] is None
