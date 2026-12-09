from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from market_intelligence.api import create_app
from market_intelligence.gameplan import (
    PreviewRequest, SaveRequest, WagerSelection, _unique_identity_candidate, quote_row, scenarios, selected_wagers, settle_strategy, summary,
)
from test_api import FakeRepository, make_settings

NOW = datetime.now(timezone.utc)
GAME = {"canonical_contest_id": "test"}


def test_result_identity_requires_one_composite_candidate():
    candidate = {"canonical_contest_id": "same-oriented-match"}
    assert _unique_identity_candidate([candidate]) is candidate
    assert _unique_identity_candidate([]) is None
    assert _unique_identity_candidate([candidate, dict(candidate)]) is None


def quote(**changes):
    return {
        "snapshot_id": 1, "snapshot_timestamp": NOW - timedelta(minutes=5),
        "home_h2h_price": -150, "away_h2h_price": 130,
        "home_spread": -3.5, "away_spread": 3.5,
        "home_spread_price": -110, "away_spread_price": -105, **changes,
    }


def row(margin=7, market="moneyline", **changes):
    return quote_row(GAME, quote(**changes), {"forecast": {"home_margin": margin}}, market, NOW)


def test_moneyline_unique_favorite_agreement_and_opposite_feasible_scenarios():
    assert row()["agreement"] == "agreement"
    opposite = row(-7)
    assert opposite["agreement"] == "disagreement"
    assert [(s["model"], s["baseline"]) for s in opposite["paired_scenarios"]] == [
        ("win", "loss"), ("loss", "win")
    ]
    assert opposite["conditional_net"]["win"] == "1.3"
    assert row(home_h2h_price=-110, away_h2h_price=-110)["baseline_pick"] is None
    assert row(home_h2h_price=10)["baseline_pick"] is None


def test_spread_benchmark_and_only_feasible_pushes_valid_opposite_lines():
    spread = row(1, market="spread")
    assert spread["model_pick"] == "away"
    assert spread["baseline_pick"] == "home"
    assert "not market prediction" in spread["baseline_label"]
    assert len(spread["paired_scenarios"]) == 2  # half-point cannot push
    assert len(row(1, market="spread", home_spread=-3, away_spread=3)["paired_scenarios"]) == 3
    assert row(3.5, market="spread")["model_pick"] is None
    assert row(1, market="spread", away_spread=4)["model_pick"] is None
    assert row(1, market="spread", away_spread_price=0)["model_pick"] is None
    assert row(1, market="spread", home_spread=float("nan"))["model_pick"] is None


def test_no_forecast_no_wager_no_fabricated_payout_or_actual_profit():
    unavailable = quote_row(GAME, quote(), {"forecast": None, "status_reason": "No history"}, "spread", NOW)
    assert unavailable["model_pick"] is None
    assert unavailable["no_wager_reason"] == "No history"
    assert unavailable["paired_scenarios"] == []
    assert unavailable["conditional_net"]["win"] is None
    assert summary([unavailable])["all"]["model_net"] is None
    assert summary([row()])["all"]["model_stake"] == 1


def test_decimal_summary_and_paired_same_rows_only():
    a = {**row(), "model_net": "0.6666666666666666666666666667", "baseline_net": "-1",
         "model_actual": "win", "baseline_actual": "loss"}
    b = {**row(), "model_net": "-1", "baseline_net": None, "model_actual": "loss"}
    result = summary([a, b])["all"]
    assert Decimal(result["model_net"]) == Decimal("-0.3333333333333333333333333333")
    assert result["paired_settled_rows"] == 1
    assert result["paired_model_net"] == a["model_net"]
    assert Decimal(result["paired_model_minus_baseline_net"]) == (
        Decimal(a["model_net"]) - Decimal(a["baseline_net"])
    )
    assert summary([row()])["all"]["paired_model_minus_baseline_net"] is None
    assert result["model_stake"] == 2 and result["unique_contests"] == 1


@pytest.mark.parametrize("values", [
    {"as_of": "2026-01-01T12:00:00"}, {"limit": 26}, {"market": "totals"},
    {"start_date": "2026-12-01", "end_date": "2026-01-01"}, {"unknown": 1},
])
def test_preview_validation(values):
    with pytest.raises(ValueError):
        PreviewRequest(**values)


def test_selection_rejects_duplicate_keys_and_client_predictions():
    args = {"preview_id": uuid4(), "row_keys": ["x", "x"], "name": "Paper", "idempotency_key": "abcdefgh"}
    with pytest.raises(ValueError):
        SaveRequest(**args)
    args["row_keys"] = ["x"]
    with pytest.raises(ValueError):
        SaveRequest(**args, forecast={"home_margin": 100})


def test_comparison_snapshot_validates_untrusted_values():
    args = {"preview_id": uuid4(), "row_keys": ["x"], "name": "Paper", "idempotency_key": "abcdefgh"}
    snapshot = {
        "contest_id": "test",
        "gi": {"prediction": {"home_points": 28, "away_points": 14}, "moneyline": None, "spread": {}},
        "mi": {"prediction": {"home_points": 30, "away_points": 20},
               "moneyline": {"kind": "outcomes", "values": {"home": 0.6, "away": 0.35, "push": 0.05}},
               "spread": {"x": {"kind": "partial", "side": "home", "probability": 0.6}}},
        "mi_as_of": "2026-11-29T18:15:00Z",
    }
    request = SaveRequest(**args, comparison_snapshot=snapshot)
    assert request.comparison_snapshot.mi.prediction.home_points == 30
    with pytest.raises(ValueError):
        SaveRequest(**args, comparison_snapshot={**snapshot, "mi": {**snapshot["mi"],
            "moneyline": {"kind": "outcomes", "values": {"home": 0.9, "away": 0.9, "push": 0}}}})
    with pytest.raises(ValueError):
        SaveRequest(**args, comparison_snapshot={**snapshot, "mi": {**snapshot["mi"], "prediction": None}})
    with pytest.raises(ValueError):
        SaveRequest(**args, comparison_snapshot={**snapshot, "mi_as_of": "2026-11-29T18:15:00"})


def test_manual_wagers_validate_sides_prices_and_preserve_model_pick():
    original = row()
    choices = [WagerSelection(row_key=original["key"], side=side) for side in ("home", "away")]
    wagers = selected_wagers([original], choices)
    assert [item["wager_pick"] for item in wagers] == ["home", "away"]
    assert [item["wager_price"] for item in wagers] == [-150, 130]
    assert all(item["model_pick"] == "home" for item in wagers)
    assert summary(wagers)["all"]["wager_stake"] == 2
    with pytest.raises(HTTPException):
        selected_wagers([row(away_h2h_price=None)], choices)
    with pytest.raises(HTTPException):
        selected_wagers([row(market="spread", away_spread=4)], choices)
    with pytest.raises(HTTPException):
        selected_wagers([original], [WagerSelection(row_key="unknown", side="home")])
    with pytest.raises(ValueError):
        SaveRequest(preview_id=uuid4(), selections=[choices[0], choices[0]], name="plan", idempotency_key="abcdefgh")


@pytest.mark.parametrize(("market", "home_score", "away_score", "side", "outcome", "profit"), [
    ("moneyline", 21, 14, "home", "win", str(Decimal(100) / Decimal(150))),
    ("moneyline", 21, 14, "away", "loss", "-1"),
    ("moneyline", 14, 21, "away", "win", "1.3"),
    ("spread", 21, 14, "home", "win", str(Decimal(100) / Decimal(110))),
    ("spread", 21, 14, "away", "loss", "-1"),
    ("spread", 17, 14, "away", "push", "0"),
])
def test_manual_wager_settlement(market, home_score, away_score, side, outcome, profit):
    source = row(market=market, home_spread=-3, away_spread=3)
    wager = selected_wagers([source], [WagerSelection(row_key=source["key"], side=side)])[0]
    settle_strategy(wager, "wager", {"home_score": home_score, "away_score": away_score}, True, False)
    assert wager["wager_actual"] == outcome
    assert wager["wager_net"] == profit
    assert wager["model_pick"] == source["model_pick"]


class Store:
    def preview(self, body, creator):
        return {"creator": creator, "limit": body.limit}

    def save(self, body, creator):
        raise HTTPException(409, "kickoff passed")

    def plans(self, creator, limit, offset, **kwargs):
        return {"items": [], "creator": creator}

    def detail(self, plan_id, creator, **kwargs):
        raise HTTPException(404, "Plan not found.")


def client(email="analyst@example.com", store=None):
    return TestClient(create_app(
        settings=make_settings(), repository=FakeRepository(), gameplan_repository=store or Store(),
        token_verifier=lambda *_: {"email": email, "email_verified": True, "sub": "principal"},
    ))


def test_api_auth_allowlist_no_store_and_errors():
    api = client()
    assert api.post("/api/v1/gameplan/preview", json={}).status_code == 401
    headers = {"Authorization": "Bearer test"}
    assert client("outsider@example.com").post("/api/v1/gameplan/preview", json={}, headers=headers).status_code == 403
    result = api.post("/api/v1/gameplan/preview", json={}, headers=headers)
    assert result.status_code == 200 and result.json()["creator"] == "analyst@example.com"
    assert result.headers["cache-control"] == "no-store"
    assert api.post("/api/v1/gameplan/preview", json={"limit": 26}, headers=headers).status_code == 422
    assert api.get("/api/v1/gameplan/plans/not-uuid/results", headers=headers).status_code == 422
    assert api.get(f"/api/v1/gameplan/plans/{uuid4()}", headers=headers).status_code == 404
    result = api.post("/api/v1/gameplan/plans", json={
        "preview_id": str(uuid4()), "row_keys": ["x"], "name": "Paper", "idempotency_key": "abcdefgh"
    }, headers=headers)
    assert result.status_code == 409


def test_plan_list_team_filter_is_trimmed_and_bounded():
    class TeamStore(Store):
        def plans(self, creator, limit, offset, **kwargs):
            return {"creator": creator, "team": kwargs["team"]}

    api = client(store=TeamStore())
    headers = {"Authorization": "Bearer test"}
    response = api.get("/api/v1/gameplan/plans", params={"team": "  Home U  "}, headers=headers)
    assert response.status_code == 200
    assert response.json() == {"creator": "analyst@example.com", "team": "Home U"}
    assert api.get("/api/v1/gameplan/plans", params={"team": "a" * 101}, headers=headers).status_code == 422
    assert api.get("/api/v1/gameplan/plans", headers=headers).status_code == 200


def test_api_database_failure_is_sanitized():
    class Broken(Store):
        def preview(self, *args):
            raise RuntimeError("private connection string")
    response = client(store=Broken()).post("/api/v1/gameplan/preview", json={}, headers={"Authorization": "Bearer test"})
    assert response.status_code == 503
    assert "private connection" not in response.text
