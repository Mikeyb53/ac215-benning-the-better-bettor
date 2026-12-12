"""Authenticated, immutable, paper-only weekly recommendations and approvals."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from market_intelligence.shared.auth import Principal, require_team_member
from market_intelligence.domain.game_replay import (
    net_profit, settle_moneyline, settle_spread, valid_american,
)
from market_intelligence.domain.plans import PreviewRequest, clean_quote, freeze
from market_intelligence.domain.weekly_agent import (
    CONTEXTUAL_TS_STRATEGY_ID, DATA_VINTAGE_POLICY, INITIAL_BANKROLL,
    MAX_STAKE_UNITS, RISK_CONFIDENCE, WEEKLY_CVAR_LIMIT,
    compatible_contextual_ts_policy, compatible_policy, contextual_ts_action,
    estimate_cvar95, expected_value, gate_new_bets, joint_scenario_profits,
    probabilities, q_learning_action,
)

UTC = timezone.utc
SPORT = "americanfootball_ncaaf"
logger = logging.getLogger(__name__)


class RecommendationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filters: PreviewRequest = Field(default_factory=PreviewRequest)
    idempotency_key: str = Field(min_length=8, max_length=128)


class RecommendationApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_keys: list[str] = Field(min_length=1, max_length=100)
    idempotency_key: str = Field(min_length=8, max_length=128)
    confirm_paper_only: bool

    @model_validator(mode="after")
    def unique_and_confirmed(self):
        if len(set(self.row_keys)) != len(self.row_keys):
            raise ValueError("row_keys must be unique")
        if not self.confirm_paper_only:
            raise ValueError("explicit paper-only confirmation is required")
        return self


class ModelResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_version: str
    strategy_id: str = "q_learning"
    strategy_name: str = "Legacy Q-learning"
    strategy_version: str = "legacy-q-learning"
    strategy_status: Literal["blocked", "research_only", "promoted"] = "blocked"
    selection_method: str = "Q-learning"
    unit_allocator: str = "Independent 1-5 unit allocator with $100 bankroll and $30 estimated weekly CVaR95 gate"
    status: Literal["blocked", "research_only", "promoted"]
    reason: str
    data_vintage_policy: str
    data_sha256: str | None = None
    training: dict[str, object] = Field(default_factory=dict)
    probability_metrics: dict[str, object] = Field(default_factory=dict)
    strategy_training: dict[str, object] = Field(default_factory=dict)
    strategy_evaluation: dict[str, object] = Field(default_factory=dict)
    training_risk_uncertainty: dict[str, object] = Field(default_factory=dict)
    promotion_gates: dict[str, bool] = Field(default_factory=dict)
    week_block_uncertainty: dict[str, object] = Field(default_factory=dict)
    execution_provider: Literal["unset"] = "unset"
    real_execution_enabled: Literal[False] = False
    manual_paper_approval_required: Literal[True] = True


class RecommendationCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    row_key: str
    strategy_id: str = "q_learning"
    canonical_contest_id: str
    home_team: str
    away_team: str
    kickoff: datetime
    market: Literal["moneyline", "spread"]
    bookmaker_key: str | None = None
    snapshot_id: int | str | None = None
    quote_timestamp: datetime
    side: Literal["home", "away"] | None = None
    american_odds: int | None = None
    home_spread: float | None = None
    p_win: float | None = None
    p_push: float = 0.0
    expected_value: float | None = None
    baseline_ev_action: Literal["bet", "abstain"] = "abstain"
    rl_action: Literal["bet", "abstain"] = "abstain"
    proposed_stake_units: int = Field(default=0, ge=0, le=MAX_STAKE_UNITS, strict=True)
    stake_units: int = Field(default=0, ge=0, le=MAX_STAKE_UNITS, strict=True)
    risk_gate: Literal["accepted", "abstain"] = "abstain"
    reason: str | None = None
    projected_cvar95_loss: float | None = None
    forecast_margin: float | None = None
    forecast_origin: str
    training_data_hash: str | None = None
    data_vintage_policy: str = DATA_VINTAGE_POLICY
    source_game_ids: list[str] = Field(default_factory=list)
    baseline_pick: str | None = None
    baseline_odds: int | None = None
    quote: dict[str, object]
    forecast: dict[str, object] | None = None
    executable: Literal[False] = False


class RecommendationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recommendation_id: UUID
    portfolio_id: UUID
    created_by: str
    created_at: datetime
    expires_at: datetime
    status: Literal["ready_for_manual_paper_review", "abstain", "expired"]
    filters: dict[str, object]
    model: ModelResponse
    source_contests: dict[str, object]
    risk_window: dict[str, object]
    risk_snapshot: dict[str, object]
    candidates: list[RecommendationCandidate]
    manual_paper_approval_required: Literal[True] = True
    real_execution_enabled: Literal[False] = False
    notice: str


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_id: UUID
    recommendation_id: UUID
    portfolio_id: UUID
    created_by: str
    created_at: datetime
    row_keys: list[str]
    stakes: dict[str, int] = Field(default_factory=dict)
    risk_snapshot: dict[str, object]
    execution_status: Literal["blocked"] = "blocked"
    notice: str


class PaperBetResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bet_id: UUID
    row_key: str
    canonical_contest_id: str
    kickoff: datetime
    home_team: str
    away_team: str
    market: Literal["moneyline", "spread"]
    side: Literal["home", "away"]
    stake_units: int = Field(ge=1, le=MAX_STAKE_UNITS, strict=True)
    american_odds: int
    home_spread: float | None = None
    outcome: Literal["win", "loss", "push", "pending", "unresolved"]
    net: str | None = None
    score_provenance: dict[str, object] | None = None


class PortfolioResultsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    portfolio_id: UUID
    as_of: datetime
    initial_bankroll: float
    settled_net: str
    bankroll: float
    reserved_future_stake: int
    available_bankroll: float
    pending_count: int
    unresolved_count: int
    risk_window: dict[str, object]
    risk_estimate: dict[str, object] | None
    bets: list[PaperBetResult]
    data_vintage_policy: str
    execution_provider: Literal["unset"] = "unset"
    real_execution_enabled: Literal[False] = False


def _american_price(value) -> int | None:
    price = valid_american(value)
    return int(price) if price is not None else None


def _json_safe(value):
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_safe(v) for v in value]
    return value


def _model_response(model: dict) -> dict:
    calibrator = model.get("calibrator") or {}
    strategy_id = model.get("active_strategy_id", "q_learning")
    strategy_name = model.get("active_strategy_name", "Legacy Q-learning")
    strategy_version = model.get("active_strategy_version", "legacy-q-learning")
    strategy_status = model.get("active_strategy_status", model.get("status", "blocked"))
    if strategy_id == CONTEXTUAL_TS_STRATEGY_ID:
        strategy_name = model.get(
            "active_strategy_name", "Linear contextual Thompson sampling challenger"
        )
        strategy_version = model.get(
            "active_strategy_version", "linear-contextual-ts-v1"
        )
        strategy_policy = model.get("contextual_ts_policy") or {}
        strategy_training = strategy_policy.get("training") or {}
        strategy_evaluation = strategy_policy.get("evaluation") or {}
        training_risk_uncertainty = strategy_policy.get("training_risk_uncertainty") or {}
    else:
        strategy_training = {}
        strategy_evaluation = (
            (model.get("evaluation") or {}).get("strategies", {}).get("q_learning") or {}
        )
        training_risk_uncertainty = {}
    return {
        "model_version": model.get("model_version", "unavailable"),
        "strategy_id": strategy_id,
        "strategy_name": strategy_name,
        "strategy_version": strategy_version,
        "strategy_status": strategy_status,
        "selection_method": (
            "Deterministic posterior-mean selection; no serving exploration"
            if strategy_id == CONTEXTUAL_TS_STRATEGY_ID
            else "Legacy tabular Q-learning selector and unit policy"
        ),
        "unit_allocator": (
            "Independent 1-5 unit allocator; $100 bankroll; estimated weekly CVaR95 <= $30"
        ),
        "status": model.get("status", "blocked"),
        "reason": model.get("reason", "No approved research artifact is configured."),
        "data_vintage_policy": model.get("data_vintage_policy", DATA_VINTAGE_POLICY),
        "data_sha256": model.get("data_sha256"),
        "training": calibrator.get("training") or {
            "games": model.get("walk_forward_forecasts", 0),
        },
        "probability_metrics": calibrator.get("probability_metrics", {}),
        "strategy_training": strategy_training,
        "strategy_evaluation": strategy_evaluation,
        "training_risk_uncertainty": training_risk_uncertainty,
        "promotion_gates": model.get("promotion_gates", {}),
        "week_block_uncertainty": calibrator.get("week_block_uncertainty", {}),
        "execution_provider": "unset",
        "real_execution_enabled": False,
        "manual_paper_approval_required": True,
    }


def _candidate_rows(preview: dict, model: dict, *, max_policy_candidates: int = 100) -> list[dict]:
    strategy_id = model.get("active_strategy_id", "q_learning")
    strategy_status = model.get("active_strategy_status", model.get("status"))
    calibrator = model.get("calibrator") or {}
    if strategy_id == CONTEXTUAL_TS_STRATEGY_ID:
        strategy_policy = model.get("contextual_ts_policy") or {}
        compatible_strategy = compatible_contextual_ts_policy(strategy_policy)
    elif strategy_id == "q_learning":
        strategy_policy = model.get("q_policy") or {}
        compatible_strategy = compatible_policy(strategy_policy)
    else:
        strategy_policy = {}
        compatible_strategy = False
    eligible_model = (
        model.get("status") == "promoted" and strategy_status == "promoted"
        and calibrator.get("status") == "promoted" and compatible_strategy
    )
    residual_model = {"status": "promoted" if eligible_model else "research_only",
                      "residuals": calibrator.get("residuals", [])}
    contests = preview.get("contests", {})
    candidates = []
    selection_contexts = {}
    for row in preview.get("rows", []):
        game_id = row.get("canonical_contest_id")
        contest = contests.get(game_id)
        if not contest:
            continue
        game = contest["game"]
        projection = contest["projection"]
        forecast = projection.get("forecast")
        quote = row.get("quote", {})
        kickoff = game["commence_time"]
        if isinstance(kickoff, str):
            kickoff = datetime.fromisoformat(kickoff)
        quote_time = quote.get("snapshot_timestamp")
        if isinstance(quote_time, str):
            quote_time = datetime.fromisoformat(quote_time)
        mean = (forecast or {}).get("home_margin")
        pick = None
        odds = None
        p_win = None
        p_push = 0.0
        ev = None
        reason = (
            "strategy_artifact_incompatible" if not compatible_strategy
            else "strategy_research_only" if strategy_status != "promoted"
            else "model_not_promoted"
        )
        side_prices = {}
        side_probabilities = {}
        if eligible_model and mean is not None and row.get("freshness") == "fresh":
            line = quote.get("home_spread") if row["market"] == "spread" else None
            probs = probabilities(residual_model, float(mean), line)
            choices = []
            if row["market"] == "moneyline":
                for side, probability, price in (
                    ("home", probs["home_win"], quote.get("home_h2h_price")),
                    ("away", probs["away_win"], quote.get("away_h2h_price")),
                ):
                    valid_price = _american_price(price)
                    if valid_price is not None and probability is not None:
                        value = expected_value({"american_odds": valid_price}, probability)
                        if value is not None:
                            choices.append((value, side, valid_price, probability, 0.0))
                            side_prices[side] = valid_price
                            side_probabilities[side] = probability
            else:
                home_line, away_line = quote.get("home_spread"), quote.get("away_spread")
                try:
                    same_line = (
                        home_line is not None and away_line is not None
                        and Decimal(str(home_line)) == -Decimal(str(away_line))
                    )
                except Exception:
                    same_line = False
                if same_line:
                    for side, probability, price in (
                        ("home", probs["home_cover"], quote.get("home_spread_price")),
                        ("away", probs["away_cover"], quote.get("away_spread_price")),
                    ):
                        valid_price = _american_price(price)
                        if valid_price is not None and probability is not None:
                            value = expected_value({
                                "american_odds": valid_price, "p_push": probs["push"] or 0
                            }, probability)
                            if value is not None:
                                choices.append((
                                    value, side, valid_price, probability, probs["push"] or 0
                                ))
                                side_prices[side] = valid_price
                                side_probabilities[side] = probability
            if choices:
                ev, pick, odds, p_win, p_push = max(choices)
                reason = "negative_or_zero_expected_value" if ev <= 0 else None
        baseline_action = "bet" if ev is not None and ev > 0 else "abstain"
        if not eligible_model:
            action = "abstain"
        elif row.get("freshness") != "fresh":
            action, reason = "abstain", "quote_not_fresh"
        elif pick is None:
            action = "abstain"
        else:
            action = "abstain"
            if ev is not None and ev <= 0:
                reason = "negative_or_zero_expected_value"
            else:
                reason = "learned_policy_abstains"
        key = str(row["key"])
        candidates.append({
            "row_key": key, "strategy_id": strategy_id,
            "canonical_contest_id": game_id,
            "home_team": game["home_team"], "away_team": game["away_team"],
            "kickoff": kickoff, "market": row["market"],
            "bookmaker_key": quote.get("bookmaker_key"),
            "snapshot_id": quote.get("snapshot_id"),
            "quote_timestamp": quote_time, "side": pick, "american_odds": odds,
            "home_spread": quote.get("home_spread") if row["market"] == "spread" else None,
            "p_win": p_win, "p_push": p_push, "expected_value": ev,
            "baseline_ev_action": baseline_action, "rl_action": action,
            "proposed_stake_units": 0, "stake_units": 0, "risk_gate": "abstain", "reason": reason,
            "projected_cvar95_loss": None, "forecast_margin": mean,
            "forecast_origin": projection.get(
                "data_vintage_policy", "unavailable"
            ) if eligible_model else "unavailable",
            "training_data_hash": projection.get("training_data_hash"),
            "data_vintage_policy": DATA_VINTAGE_POLICY,
            "source_game_ids": game.get("source_game_ids", []),
            "baseline_pick": row.get("baseline_pick"),
            "baseline_odds": _american_price(row.get("baseline_price")),
            "quote": clean_quote(quote), "forecast": forecast, "executable": False,
        })
        if eligible_model and side_prices:
            selection_contexts[key] = {
                "id": key, "canonical_contest_id": game_id,
                "market": row["market"], "forecast_margin": mean,
                "side_prices": side_prices, "side_probabilities": side_probabilities,
                "p_push": p_push,
            }
    if eligible_model:
        if strategy_id == CONTEXTUAL_TS_STRATEGY_ID:
            for candidate in candidates:
                context = selection_contexts.get(candidate["row_key"])
                if context is None:
                    continue
                side = contextual_ts_action(strategy_policy, context)
                if side not in {"home", "away"}:
                    candidate.update(rl_action="abstain", reason="contextual_ts_abstains")
                    continue
                candidate.update(
                    side=side,
                    american_odds=context["side_prices"][side],
                    p_win=context["side_probabilities"][side],
                    p_push=context["p_push"] if candidate["market"] == "spread" else 0.0,
                    expected_value=expected_value(
                        {
                            "american_odds": context["side_prices"][side],
                            "p_push": context["p_push"] if candidate["market"] == "spread" else 0.0,
                        },
                        context["side_probabilities"][side],
                    ),
                    rl_action="bet", proposed_stake_units=MAX_STAKE_UNITS, reason=None,
                )
            potential = [row for row in candidates if row["rl_action"] == "bet"]
        else:
            potential = [
                row for row in candidates
                if row["side"] is not None and row["expected_value"] is not None
                and row["expected_value"] > 0 and row["reason"] != "quote_not_fresh"
            ]
        potential.sort(key=lambda r: (r["kickoff"], r["row_key"]))
        exposed = 0
        if strategy_id == "q_learning":
            for index, candidate in enumerate(potential):
                action = q_learning_action(
                    strategy_policy, {"expected_value": candidate["expected_value"]},
                    exposed=exposed, remaining=len(potential) - index,
                )
                if action:
                    candidate.update(rl_action="bet", proposed_stake_units=action, reason=None)
                    exposed += action
    active = [r for r in candidates if r["rl_action"] == "bet"]
    active.sort(key=lambda r: (-float(r.get("expected_value") or 0), r["kickoff"], r["row_key"]))
    selected_ids = {row["row_key"] for row in active[:max_policy_candidates]}
    for candidate in candidates:
        if candidate["rl_action"] == "bet" and candidate["row_key"] not in selected_ids:
            candidate.update(rl_action="abstain", reason="policy_opportunity_limit")
    return candidates


class BettingAgentRepository:
    def __init__(self, database, *, model_path: str | None = None):
        self.database = database
        self.model_path = model_path if model_path is not None else os.getenv("BETTING_AGENT_MODEL_PATH")
        self.strategy_id = os.getenv("BETTING_AGENT_STRATEGY", "q_learning")

    @contextmanager
    def transaction(self, *, saving=False, readonly=False):
        with self.database.connection() as connection:
            cursor = connection.cursor()
            try:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL " +
                               ("READ COMMITTED" if saving else "REPEATABLE READ") +
                               (" READ ONLY" if readonly else ""))
                cursor.execute("SET LOCAL statement_timeout = '20s'")
                yield cursor
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                cursor.close()

    @staticmethod
    def rows(cursor):
        names = [col[0] for col in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]

    def model(self) -> dict:
        if self.strategy_id not in {"q_learning", CONTEXTUAL_TS_STRATEGY_ID}:
            return {
                "model_version": "unavailable", "status": "blocked",
                "active_strategy_id": self.strategy_id,
                "active_strategy_status": "blocked",
                "reason": "BETTING_AGENT_STRATEGY is unsupported; recommendations abstain.",
                "data_vintage_policy": DATA_VINTAGE_POLICY,
            }
        if not self.model_path:
            return {
                "model_version": "unavailable", "status": "blocked",
                "active_strategy_id": self.strategy_id,
                "active_strategy_status": "blocked",
                "reason": "BETTING_AGENT_MODEL_PATH is unset; paper recommendations abstain.",
                "data_vintage_policy": DATA_VINTAGE_POLICY,
            }
        try:
            path = self.model_path
            if path.startswith("gs://"):
                from google.cloud import storage
                bucket, _, name = path.removeprefix("gs://").partition("/")
                if not bucket or not name:
                    raise ValueError("invalid_model_uri")
                raw = storage.Client().bucket(bucket).blob(name).download_as_bytes()
            else:
                raw = Path(path).read_bytes()
            model = json.loads(raw)
            if (
                not isinstance(model, dict)
                or model.get("status") not in {"blocked", "research_only", "promoted"}
                or model.get("data_vintage_policy") != DATA_VINTAGE_POLICY
            ):
                raise ValueError("invalid_model_artifact")
            gates = model.get("promotion_gates", {})
            if model.get("status") == "promoted":
                required_gates = {
                    "calibration_passed", "at_least_200_heldout_rows",
                    "at_least_200_heldout_contests", "at_least_12_heldout_weeks",
                    "positive_rl_net_profit",
                    "rl_beats_ev_allocator", "positive_week_block_lower_bound",
                    "estimated_weekly_cvar_within_budget",
                }
                calibrator = model.get("calibrator") or {}
                policy = model.get("q_policy") or {}
                if (
                    set(gates) != required_gates
                    or any(gates.get(key) is not True for key in required_gates)
                    or calibrator.get("status") != "promoted"
                    or len(calibrator.get("residuals", [])) < 50
                    or not compatible_policy(policy)
                    or not isinstance(model.get("data_sha256"), str)
                    or len(model["data_sha256"]) != 64
                ):
                    raise ValueError("promotion_gate_failed")
            model["active_strategy_id"] = self.strategy_id
            if self.strategy_id == CONTEXTUAL_TS_STRATEGY_ID:
                policy = model.get("contextual_ts_policy")
                if not compatible_contextual_ts_policy(policy):
                    raise ValueError("contextual_ts_artifact_incompatible")
                ts_gates = policy.get("promotion_gates", {})
                if policy.get("status") == "promoted":
                    required_ts_gates = {
                        "calibration_passed", "at_least_200_heldout_opportunities",
                        "at_least_200_heldout_contests", "at_least_12_heldout_weeks",
                        "positive_contextual_ts_net_profit",
                        "contextual_ts_beats_q_learning_matched",
                        "contextual_ts_beats_ev_allocator",
                        "positive_week_block_lower_bound",
                        "observed_weekly_cvar_within_budget",
                        "modeled_weekly_cvar_within_budget",
                        "training_risk_uncertainty_within_limit",
                        "untouched_temporal_test_data_available",
                    }
                    if (
                        set(ts_gates) != required_ts_gates
                        or any(ts_gates.get(key) is not True for key in required_ts_gates)
                        or model.get("data_vintage_policy") != "untouched_temporal_holdout"
                    ):
                        raise ValueError("contextual_ts_promotion_gate_failed")
                model["active_strategy_status"] = policy["status"]
                model["active_strategy_version"] = policy["strategy_version"]
                model["active_strategy_name"] = "Linear contextual Thompson sampling challenger"
                model["status"] = policy["status"]
                model["reason"] = policy.get("reason", "Research-only contextual strategy.")
                model["promotion_gates"] = ts_gates
            else:
                model["active_strategy_status"] = model.get("status", "blocked")
                model["active_strategy_version"] = model.get("model_version", "legacy-q-learning")
                model["active_strategy_name"] = "Legacy Q-learning"
            return model
        except Exception as error:
            logger.warning("Betting-agent model artifact unavailable (%s)", type(error).__name__)
            return {
                "model_version": "unavailable", "status": "blocked",
                "active_strategy_id": self.strategy_id,
                "active_strategy_status": "blocked",
                "reason": "Configured paper model artifact is invalid or unavailable; recommendations abstain.",
                "data_vintage_policy": DATA_VINTAGE_POLICY,
            }

    @staticmethod
    def _cursor_now(cursor):
        cursor.execute("SELECT clock_timestamp()")
        value = cursor.fetchone()[0]
        return value.astimezone(UTC)

    @staticmethod
    def _scores(cursor, contest_ids: list[str], now: datetime) -> dict:
        if not contest_ids:
            return {}
        cursor.execute(
            """SELECT * FROM market_intel.contest_scores_at(%s)
               WHERE canonical_contest_id=ANY(%s)""", (now, contest_ids),
        )
        return {row["canonical_contest_id"]: row for row in BettingAgentRepository.rows(cursor)}

    @staticmethod
    def _settle(bet: dict, score: dict | None, now: datetime) -> dict:
        kickoff = bet["kickoff"]
        if isinstance(kickoff, str):
            kickoff = datetime.fromisoformat(kickoff)
        same_sources = bool(
            score and list(score.get("source_game_ids") or [])
            == list(bet.get("source_game_ids") or [])
        )
        valid = (
            now >= kickoff and same_sources and score.get("completed") is True
            and score.get("mapping_status") in {"exact", "reconciled"}
            and score.get("home_score") is not None and score.get("away_score") is not None
        )
        outcome = None
        net = None
        if valid:
            if bet["market"] == "moneyline":
                outcome = settle_moneyline(
                    bet["side"], score["home_score"], score["away_score"]
                )
            else:
                outcome = settle_spread(
                    score["home_score"], score["away_score"], bet["home_spread"]
                )
                if bet["side"] == "away" and outcome in {"win", "loss"}:
                    outcome = "loss" if outcome == "win" else "win"
            if outcome:
                unit_net = net_profit(bet["american_odds"], outcome)
                net = unit_net * Decimal(bet.get("stake_units", 1)) if unit_net is not None else None
        status = outcome or ("pending" if now < kickoff else "unresolved")
        return {
            "outcome": status, "net": str(net) if net is not None else None,
            "score_provenance": freeze(score) if score else None,
            "score_mapping_valid": same_sources and (
                score.get("mapping_status") in {"exact", "reconciled"}
            ) if score else False,
        }

    def _portfolio_state(self, cursor, portfolio_id: str, owner: str, now: datetime) -> dict:
        cursor.execute(
            """SELECT portfolio_id,initial_bankroll FROM market_intel.betting_agent_portfolios
               WHERE portfolio_id=%s AND owner=%s FOR UPDATE""", (portfolio_id, owner),
        )
        portfolio = cursor.fetchone()
        if not portfolio:
            raise HTTPException(404, "Portfolio not found.")
        initial = float(portfolio[1])
        cursor.execute(
            """SELECT bet_id,payload FROM market_intel.betting_agent_paper_bets
               WHERE portfolio_id=%s ORDER BY created_at,bet_id""", (portfolio_id,),
        )
        stored = self.rows(cursor)
        ids = sorted({str(row["payload"]["canonical_contest_id"]) for row in stored})
        scores = self._scores(cursor, ids, now)
        bets, active, settled_net, unresolved = [], [], Decimal(0), 0
        horizon = now + timedelta(days=7)
        for item in stored:
            bet = item["payload"]
            result = self._settle(bet, scores.get(str(bet["canonical_contest_id"])), now)
            bet["bet_id"] = str(item["bet_id"])
            bet.update(result)
            bets.append(bet)
            if result["net"] is not None:
                settled_net += Decimal(result["net"])
            elif result["outcome"] == "unresolved":
                unresolved += 1
            kickoff = bet["kickoff"]
            if isinstance(kickoff, str):
                kickoff = datetime.fromisoformat(kickoff)
            if result["outcome"] == "pending" and now <= kickoff <= horizon:
                active.append(bet)
        bankroll = initial + float(settled_net)
        reserved = sum(bet.get("stake_units", 1) for bet in active)
        return {
            "portfolio_id": str(portfolio_id), "initial_bankroll": initial,
            "settled_net": str(settled_net), "bankroll": bankroll,
            "available_bankroll": max(0.0, bankroll - reserved),
            "active_bets": active, "bets": bets, "unresolved_count": unresolved,
            "pending_count": sum(b["outcome"] == "pending" for b in bets),
            "reserved_future_stake": reserved,
            "risk_window_start": now, "risk_window_end": horizon,
        }

    def lookup(self, owner: str, idempotency_key: str, request_hash: str):
        with self.transaction(readonly=True) as cursor:
            cursor.execute(
                """SELECT request_hash,payload FROM market_intel.betting_agent_recommendations
                   WHERE created_by=%s AND idempotency_key=%s""",
                (owner, idempotency_key),
            )
            row = cursor.fetchone()
            if not row:
                return None
            if row[0] != request_hash:
                raise HTTPException(409, "Idempotency key already used for a different request.")
            return freeze(row[1])

    def recommend(self, preview: dict, *, owner: str, request_hash: str,
                  idempotency_key: str, model: dict):
        candidates = _candidate_rows(preview, model)
        now = datetime.now(UTC)
        residuals = (model.get("calibrator") or {}).get("residuals", [])
        model_for_risk = {
            "model_version": model.get("model_version"),
            "data_sha256": model.get("data_sha256"),
            "residuals": residuals,
        }
        with self.transaction(saving=True) as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (owner + ":" + idempotency_key,),
            )
            cursor.execute(
                """SELECT request_hash,payload FROM market_intel.betting_agent_recommendations
                   WHERE created_by=%s AND idempotency_key=%s""", (owner, idempotency_key),
            )
            existing = cursor.fetchone()
            if existing:
                if existing[0] != request_hash:
                    raise HTTPException(409, "Idempotency key already used for a different request.")
                return freeze(existing[1])
            cursor.execute(
                """INSERT INTO market_intel.betting_agent_portfolios
                   (portfolio_id,owner,initial_bankroll) VALUES (%s,%s,%s)
                   ON CONFLICT (owner) DO NOTHING""",
                (str(uuid4()), owner, INITIAL_BANKROLL),
            )
            cursor.execute(
                """SELECT portfolio_id FROM market_intel.betting_agent_portfolios
                   WHERE owner=%s FOR UPDATE""", (owner,),
            )
            portfolio_id = str(cursor.fetchone()[0])
            now = self._cursor_now(cursor)
            portfolio = self._portfolio_state(cursor, portfolio_id, owner, now)
            if portfolio["unresolved_count"]:
                for candidate in candidates:
                    if candidate["rl_action"] == "bet":
                        candidate.update(rl_action="abstain", reason="unresolved_prior_paper_result")
            selected = [row for row in candidates if row["rl_action"] == "bet"]
            risk = None
            if residuals and model.get("status") == "promoted":
                gate = gate_new_bets(
                    [{**row, "stake_units": row["proposed_stake_units"], "policy_action": "bet"} for row in selected],
                    portfolio["active_bets"], residuals,
                    bankroll=portfolio["bankroll"], limit=WEEKLY_CVAR_LIMIT,
                    scenarios=5000, seed=int((model.get("data_sha256") or "0")[:8], 16),
                )
                risk = gate
                by_key = {row["row_key"]: row for row in gate["decisions"]}
                for candidate in candidates:
                    decision = by_key.get(candidate["row_key"])
                    if decision:
                        candidate.update(
                            stake_units=decision["stake_units"],
                            risk_gate=decision["risk_gate"],
                            reason=decision.get("reason"),
                            projected_cvar95_loss=decision.get("projected_cvar95_loss"),
                        )
            else:
                for candidate in selected:
                    candidate.update(rl_action="abstain", reason="model_not_promoted")
            now = self._cursor_now(cursor)
            recommendation_id = str(uuid4())
            expires = now + timedelta(minutes=15)
            accepted = sum(row["stake_units"] > 0 for row in candidates)
            response = {
                "recommendation_id": recommendation_id, "portfolio_id": portfolio_id,
                "created_by": owner, "created_at": now, "expires_at": expires,
                "status": "ready_for_manual_paper_review" if accepted else "abstain",
                "filters": preview.get("filters", {}),
                "model": _model_response(model),
                "source_contests": {
                    key: {"game": value["game"], "projection": value["projection"]}
                    for key, value in preview.get("contests", {}).items()
                },
                "risk_window": {
                    "start": now, "end": now + timedelta(days=7),
                    "method": "rolling upcoming 7 UTC days across all existing unresolved commitments; not a new daily allowance",
                    "limit": WEEKLY_CVAR_LIMIT, "confidence": RISK_CONFIDENCE,
                    "limit_is_hard_max_loss": False,
                },
                "risk_snapshot": {
                    "prior_pending_bets": portfolio["pending_count"],
                    "prior_reserved_stake_units": portfolio["reserved_future_stake"],
                    "prior_unresolved_bets": portfolio["unresolved_count"],
                    "prior_bankroll": portfolio["bankroll"],
                    "estimated_portfolio_risk": risk["estimated_portfolio_risk"] if risk else None,
                    "model_data_sha256": model.get("data_sha256"),
                    "policy": "No new stake when model is research-only, results are unresolved, bankroll is unavailable, or estimated 95% CVaR exceeds $30.",
                },
                "candidates": candidates, "manual_paper_approval_required": True,
                "real_execution_enabled": False,
                "notice": (
                    "Paper-only, $1 integer units, at most 5 per opportunity, human approval required. "
                    "The action bound is not a risk guarantee. Forecast means are "
                    "probabilities only through the calibrated residual artifact; model/policy "
                    "must pass chronological heldout promotion gates. Same-contest markets/books "
                    "share margin scenarios; intercontest outcomes are approximated as independent. "
                    "CVaR is a sample estimate, not a hard loss cap. Real provider is unset and execution blocked."
                ),
            }
            private_risk_model = {
                **model_for_risk, "status": model.get("status", "blocked"),
            }
            cursor.execute(
                """INSERT INTO market_intel.betting_agent_recommendations
                   (recommendation_id,portfolio_id,created_by,expires_at,idempotency_key,
                    request_hash,payload,risk_model)
                   VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)""",
                (recommendation_id, portfolio_id, owner, expires, idempotency_key,
                 request_hash, json.dumps(_json_safe(response)), json.dumps(private_risk_model)),
            )
            return freeze(_json_safe(response))

    def _source_revalidate(self, cursor, recommendation: dict, selected: list[dict], now: datetime):
        contests = recommendation.get("source_contests", {})
        if not contests:
            raise HTTPException(409, "Recommendation source provenance is unavailable.")
        cursor.execute("SELECT market_intel.gameplan_lock_sources()")
        chosen = {row["canonical_contest_id"] for row in selected}
        frozen = {key: val for key, val in contests.items() if key in chosen}
        cursor.execute(
            "SELECT * FROM market_intel.canonical_contests WHERE canonical_contest_id=ANY(%s)",
            (list(frozen),),
        )
        current_contests = {row["canonical_contest_id"]: row for row in self.rows(cursor)}
        for key, contest in frozen.items():
            if key not in current_contests or freeze(current_contests[key]) != contest["game"]:
                raise HTTPException(409, "Contest identity or kickoff changed; request fresh recommendations.")
        snapshots = {row["quote"]["snapshot_id"] for row in selected}
        cursor.execute(
            "SELECT * FROM market_intel.gameday_quote_history WHERE snapshot_id=ANY(%s)",
            (list(snapshots),),
        )
        current_quotes = {
            (str(row["snapshot_id"]), row["canonical_contest_id"]): freeze(clean_quote(row))
            for row in self.rows(cursor)
        }
        for row in selected:
            key = (str(row["quote"]["snapshot_id"]), row["canonical_contest_id"])
            if current_quotes.get(key) != row["quote"]:
                raise HTTPException(409, "Selected quote changed; request fresh recommendations.")
            q = row["quote"]
            quote_at = datetime.fromisoformat(q["snapshot_timestamp"])
            kickoff = datetime.fromisoformat(row["kickoff"])
            source_kickoff = datetime.fromisoformat(q["quote_source_kickoff"])
            if not (quote_at <= now and quote_at < kickoff and quote_at < source_kickoff):
                raise HTTPException(409, "Selected quote is no longer a valid pregame price.")

    def approve(self, recommendation_id: UUID, request: RecommendationApprovalRequest, *, owner: str):
        request_hash = _approval_request_hash(recommendation_id, request)
        with self.transaction(saving=True) as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (owner + ":" + request.idempotency_key,),
            )
            cursor.execute(
                """SELECT request_hash,payload FROM market_intel.betting_agent_approvals
                   WHERE created_by=%s AND idempotency_key=%s""",
                (owner, request.idempotency_key),
            )
            existing = cursor.fetchone()
            if existing:
                if existing[0] != request_hash:
                    raise HTTPException(409, "Idempotency key already used for a different approval.")
                return freeze(existing[1])
            cursor.execute(
                """SELECT r.payload,r.risk_model,r.expires_at,r.portfolio_id
                   FROM market_intel.betting_agent_recommendations r
                   WHERE r.recommendation_id=%s AND r.created_by=%s FOR UPDATE""",
                (str(recommendation_id), owner),
            )
            stored = cursor.fetchone()
            if not stored:
                raise HTTPException(404, "Recommendation not found.")
            payload, risk_model, expires, portfolio_id = stored
            if payload.get("model", {}).get("status") != "promoted":
                raise HTTPException(409, "Research-only or blocked recommendations cannot be approved.")
            now = self._cursor_now(cursor)
            if now >= expires:
                raise HTTPException(409, "Recommendation expired; request a fresh preview.")
            keys = set(request.row_keys)
            rows = {row["row_key"]: row for row in payload.get("candidates", [])}
            selected = [rows[key] for key in keys if key in rows]
            if len(selected) != len(keys) or any(
                type(row.get("stake_units")) is not int
                or not 1 <= row["stake_units"] <= MAX_STAKE_UNITS
                or row.get("risk_gate") != "accepted" for row in selected
            ):
                raise HTTPException(409, "Only risk-approved paper recommendations may be selected.")
            if now >= min(datetime.fromisoformat(row["kickoff"]) for row in selected):
                raise HTTPException(409, "A selected contest has kicked off.")
            self._source_revalidate(cursor, payload, selected, now)
            cursor.execute(
                """SELECT portfolio_id,initial_bankroll FROM market_intel.betting_agent_portfolios
                   WHERE portfolio_id=%s AND owner=%s FOR UPDATE""", (portfolio_id, owner),
            )
            if cursor.fetchone() is None:
                raise HTTPException(404, "Portfolio not found.")
            portfolio = self._portfolio_state(cursor, str(portfolio_id), owner, now)
            if portfolio["unresolved_count"]:
                raise HTTPException(409, "Unresolved prior paper results block new approvals.")
            selected_risk = [
                {**row, "policy_action": "bet", "expected_value": row["expected_value"]}
                for row in selected
            ]
            gate = gate_new_bets(
                selected_risk, portfolio["active_bets"], risk_model.get("residuals", []),
                bankroll=portfolio["bankroll"], limit=WEEKLY_CVAR_LIMIT,
                scenarios=10000, seed=int((risk_model.get("data_sha256") or "0")[:8], 16),
            )
            accepted = {row["row_key"]: row["stake_units"] for row in gate["accepted"]}
            if accepted != {row["row_key"]: row["stake_units"] for row in selected}:
                raise HTTPException(409, "Portfolio rolling 7-day risk/bankroll gate changed; request new recommendations.")
            cursor.execute(
                """SELECT row_key FROM market_intel.betting_agent_paper_bets
                   WHERE portfolio_id=%s AND row_key=ANY(%s)""",
                (str(portfolio_id), list(keys)),
            )
            if cursor.fetchall():
                raise HTTPException(409, "One or more selected quote/market paper exposures were already approved.")
            approval_id = str(uuid4())
            approval = {
                "approval_id": approval_id, "recommendation_id": str(recommendation_id),
                "portfolio_id": str(portfolio_id), "created_by": owner,
                "created_at": now, "row_keys": sorted(keys),
                "stakes": {row["row_key"]: row["stake_units"] for row in selected},
                "risk_snapshot": gate["estimated_portfolio_risk"],
                "model_data_sha256": risk_model.get("data_sha256"),
                "execution_status": "blocked",
                "notice": "Authenticated manual approval records paper intent only; no provider call or real wager occurred.",
            }
            cursor.execute(
                """INSERT INTO market_intel.betting_agent_approvals
                   (approval_id,portfolio_id,recommendation_id,created_by,idempotency_key,
                    request_hash,payload)
                   VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                (approval_id, portfolio_id, str(recommendation_id), owner,
                 request.idempotency_key, request_hash, json.dumps(_json_safe(approval))),
            )
            for row in selected:
                bet = {
                    **row,
                    "model_data_sha256": risk_model.get("data_sha256"),
                }
                cursor.execute(
                    """INSERT INTO market_intel.betting_agent_paper_bets
                       (bet_id,approval_id,recommendation_id,portfolio_id,row_key,
                        canonical_contest_id,kickoff,payload)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb)""",
                    (str(uuid4()), approval_id, str(recommendation_id), portfolio_id,
                     row["row_key"], row["canonical_contest_id"], row["kickoff"],
                     json.dumps(_json_safe(bet))),
                )
            return freeze(_json_safe(approval))

    def _stored_recommendation(self, recommendation_id: UUID, owner: str):
        with self.transaction(readonly=True) as cursor:
            cursor.execute(
                """SELECT payload,expires_at FROM market_intel.betting_agent_recommendations
                   WHERE recommendation_id=%s AND created_by=%s""",
                (str(recommendation_id), owner),
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(404, "Recommendation not found.")
            payload = freeze(row[0])
            payload["expires_at"] = row[1].isoformat()
            payload["status"] = "expired" if datetime.now(UTC) >= row[1] and payload["status"] != "abstain" else payload["status"]
            return payload

    def results(self, portfolio_id: UUID, owner: str):
        with self.transaction(readonly=True) as cursor:
            cursor.execute(
                "SELECT portfolio_id FROM market_intel.betting_agent_portfolios WHERE portfolio_id=%s AND owner=%s",
                (str(portfolio_id), owner),
            )
            if cursor.fetchone() is None:
                raise HTTPException(404, "Portfolio not found.")
        with self.transaction() as cursor:
            now = self._cursor_now(cursor)
            state = self._portfolio_state(cursor, str(portfolio_id), owner, now)
        current_model = self.model()
        residuals = (current_model.get("calibrator") or {}).get("residuals", [])
        risk = None
        if residuals:
            risk = estimate_cvar95(joint_scenario_profits(
                state["active_bets"], residuals, scenarios=10000,
                seed=int((current_model.get("data_sha256") or "0")[:8], 16),
            )
            )
        settled = Decimal(state["settled_net"])
        public_bets = [{
            key: value for key, value in bet.items()
            if key in {
                "bet_id", "row_key", "canonical_contest_id", "kickoff",
                "home_team", "away_team", "market", "side", "stake_units",
                "american_odds", "home_spread", "outcome", "net", "score_provenance",
            }
        } for bet in state["bets"]]
        return freeze({
            "portfolio_id": state["portfolio_id"], "as_of": now,
            "initial_bankroll": state["initial_bankroll"], "settled_net": str(settled),
            "bankroll": state["bankroll"],
            "reserved_future_stake": state["reserved_future_stake"],
            "available_bankroll": state["available_bankroll"],
            "pending_count": state["pending_count"], "unresolved_count": state["unresolved_count"],
            "risk_window": {"start": state["risk_window_start"], "end": state["risk_window_end"],
                            "days": 7, "rolling": True, "limit_is_hard_max_loss": False},
            "risk_estimate": risk, "bets": public_bets,
            "data_vintage_policy": DATA_VINTAGE_POLICY,
            "execution_provider": "unset", "real_execution_enabled": False,
        })


def _hash_request(filters: dict) -> str:
    return hashlib.sha256(
        json.dumps(filters, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _approval_request_hash(
    recommendation_id: UUID, request: RecommendationApprovalRequest,
) -> str:
    body = request.model_dump(mode="json")
    body["row_keys"] = sorted(body["row_keys"])
    body["recommendation_id"] = str(recommendation_id)
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def install_routes(app, store, gameplan_store):
    def call(operation):
        try:
            return operation()
        except HTTPException:
            raise
        except Exception as error:
            logger.warning("Betting-agent operation unavailable (%s)", type(error).__name__)
            raise HTTPException(
                503, "Paper betting agent unavailable; verify migration 009, source migrations, grants, and model artifact."
            ) from None

    @app.get("/api/v1/betting-agent/model", response_model=ModelResponse)
    def model_status(principal: Principal = Depends(require_team_member)):
        del principal
        return call(lambda: _model_response(store().model()))

    @app.post(
        "/api/v1/betting-agent/recommendations",
        response_model=RecommendationResponse,
        status_code=201,
    )
    def recommendations(body: RecommendationsRequest, principal: Principal = Depends(require_team_member)):
        now = datetime.now(UTC)
        end = now + timedelta(days=7)
        requested_from = body.filters.kickoff_from
        requested_to = body.filters.kickoff_to
        if requested_from and requested_from > end:
            raise HTTPException(422, "kickoff_from is outside the upcoming 7-day window.")
        if requested_to and requested_to < now:
            raise HTTPException(422, "kickoff_to is before the current time.")
        low = max(now, requested_from) if requested_from else now
        high = min(end, requested_to) if requested_to else end
        if low > high:
            raise HTTPException(422, "No kickoff interval remains inside the next 7 days.")
        filters = body.filters.model_dump(mode="json")
        filters.update({
            "kickoff_from": low.isoformat(), "kickoff_to": high.isoformat(),
            "as_of": now.isoformat(), "snapshot_mode": "latest", "freshness": "fresh",
        })
        bounded = PreviewRequest.model_validate(filters)
        request_hash = _hash_request(bounded.model_dump(mode="json"))
        repository = store()
        prior = call(lambda: repository.lookup(principal.email, body.idempotency_key, request_hash))
        if prior:
            return prior
        model = call(repository.model)
        preview = call(lambda: gameplan_store().preview(bounded, principal.email))
        return call(lambda: repository.recommend(
            preview, owner=principal.email, request_hash=request_hash,
            idempotency_key=body.idempotency_key, model=model,
        ))

    @app.get(
        "/api/v1/betting-agent/recommendations/{recommendation_id}",
        response_model=RecommendationResponse,
    )
    def recommendation_detail(recommendation_id: UUID, principal: Principal = Depends(require_team_member)):
        return call(lambda: store()._stored_recommendation(recommendation_id, principal.email))

    @app.post(
        "/api/v1/betting-agent/recommendations/{recommendation_id}/approve",
        response_model=ApprovalResponse,
        status_code=201,
    )
    def approve(
        recommendation_id: UUID, body: RecommendationApprovalRequest,
        principal: Principal = Depends(require_team_member),
    ):
        return call(lambda: store().approve(recommendation_id, body, owner=principal.email))

    @app.get(
        "/api/v1/betting-agent/portfolios/{portfolio_id}/results",
        response_model=PortfolioResultsResponse,
    )
    def portfolio_results(portfolio_id: UUID, principal: Principal = Depends(require_team_member)):
        return call(lambda: store().results(portfolio_id, principal.email))
