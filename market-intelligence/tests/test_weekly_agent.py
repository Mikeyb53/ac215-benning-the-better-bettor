from datetime import datetime, timedelta, timezone

import numpy as np

from market_intelligence.domain.weekly_agent import (
    american_profit,
    _candidate_opportunities,
    build_training_result,
    compatible_contextual_ts_policy,
    contextual_features,
    contextual_ts_action,
    contextual_ts_evaluation_actions,
    estimate_cvar95,
    expected_value,
    evaluate_paper_strategies,
    fit_margin_calibrator,
    gate_new_bets,
    implied_probability,
    joint_scenario_profits,
    probabilities,
    q_learning_action,
    train_contextual_ts,
    train_q_learning,
    walk_forward_margin_forecasts,
)

UTC = timezone.utc


def game(game_id, kickoff, home, away, home_score, away_score, **extra):
    return {
        "game_id": game_id, "commence_time": kickoff, "home_team": home, "away_team": away,
        "home_score": home_score, "away_score": away_score, "completed": True,
        "mapping_status": "exact", **extra,
    }


def bet(contest="a", *, side="home", market="moneyline", mean=0, line=0, odds=-110):
    return {
        "id": f"{contest}-{side}-{market}", "canonical_contest_id": contest,
        "forecast_margin": mean, "market": market, "side": side,
        "home_spread": line, "american_odds": odds, "stake_units": 1,
        "policy_action": "bet",
    }


def test_walk_forward_uses_only_completed_prior_seasons_and_labels_vintage():
    kickoff = datetime(2023, 9, 1, tzinfo=UTC)
    history = [
        game("h1", kickoff - timedelta(days=500), "A", "B", 24, 10),
        game("h2", kickoff - timedelta(days=400), "B", "A", 14, 17),
        game("h3", kickoff - timedelta(days=300), "A", "B", 28, 14),
        game("t1", kickoff, "A", "B", 21, 14),
    ]
    forecasts = walk_forward_margin_forecasts(history, minimum_train_games=3, team_minimum=1)
    assert len(forecasts) == 1
    assert forecasts[0]["game_id"] == "t1"
    assert forecasts[0]["training_games"] == 3
    assert forecasts[0]["training_last_kickoff"] + timedelta(hours=24) <= kickoff
    assert forecasts[0]["source_cutoff"] == kickoff - timedelta(hours=24)
    assert forecasts[0]["data_vintage_policy"] == "current_revision_backtest"
    changed_future = history + [
        game("future", kickoff + timedelta(days=365), "A", "B", 99, 0)
    ]
    assert walk_forward_margin_forecasts(
        changed_future, minimum_train_games=3, team_minimum=1
    )[0]["forecast_margin"] == forecasts[0]["forecast_margin"]


def test_calibrator_refuses_insufficient_data_and_never_promotes_small_sample():
    model = fit_margin_calibrator([], min_calibration_games=2, min_heldout_games=2)
    assert model["status"] == "blocked"
    assert model["residuals"] == []
    assert probabilities({"status": "research_only", "residuals": [0]}, 1)["eligible"] is False


def test_calibrator_keeps_a_chronological_test_block_and_reports_market_metrics():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    rows = []
    for index in range(300):
        mean = -4.0 if index % 2 else 4.0
        residual = -10.0 if index % 4 < 2 else 10.0
        actual = mean + residual
        rows.append({
            "game_id": str(index), "canonical_contest_id": str(index),
            "kickoff": start + timedelta(days=index),
            "forecast_margin": mean, "actual_margin": actual,
            "home_spread": -mean, "home_h2h_price": -110, "away_h2h_price": -110,
            "home_spread_price": -110, "away_spread_price": -110,
        })
    model = fit_margin_calibrator(rows, min_calibration_games=100, min_heldout_games=50)
    assert model["status"] in {"research_only", "promoted"}
    assert model["data_vintage_policy"] == "current_revision_backtest"
    assert model["training"]["calibration_games"] == 210
    assert model["training"]["heldout_games"] == 90
    assert model["probability_metrics"]["moneyline_model"]["n"] == 90
    assert model["probability_metrics"]["moneyline_market"]["n"] == 90
    assert len(model["residuals"]) == 300
    assert model["data_sha256"] and model["week_block_uncertainty"]["weeks"] > 2
    assert probabilities(model, 5)["eligible"] == (model["status"] == "promoted")


def test_american_prices_and_moneyline_probability_are_validated():
    assert american_profit(-110, "win") == 100 / 110
    assert american_profit(130, "win") == 1.3
    assert american_profit(-110, "push") == 0
    assert american_profit(-99, "win") is None
    assert implied_probability(-110, -110) == 0.5
    assert round(implied_probability(-100, 110), 6) == 0.512195
    assert round(expected_value({"american_odds": 100}, 0.6), 7) == 0.2
    assert expected_value({"american_odds": 0}, 0.9) is None


def test_joint_scenarios_share_contest_outcomes_across_markets_and_books():
    residuals = [-20, 20]
    portfolio = [
        bet("same", side="home", market="moneyline", odds=100),
        bet("same", side="home", market="spread", line=0, odds=100),
        {**bet("same", side="home", market="moneyline", odds=-110), "id": "second-book"},
    ]
    profits = joint_scenario_profits(portfolio, residuals, scenarios=1000, seed=7)
    assert set(np.round(np.unique(profits), 6)) == {-3.0, 2.909091}
    risk = estimate_cvar95(profits)
    assert risk["cvar_loss"] == 3.0
    assert risk["confidence"] == 0.95
    assert "not a hard maximum-loss" in risk["method"]
    hedged = joint_scenario_profits([
        bet("same", side="home", odds=100),
        bet("same", side="away", odds=100, market="spread", line=0),
        {**bet("same", side="away", odds=100), "id": "book-b"},
    ], residuals, scenarios=1000, seed=7)
    assert set(hedged) == {-1.0, 1.0}


def test_existing_weekly_exposure_is_rechecked_before_new_paper_stakes():
    residuals = [-10, 10]
    existing = [bet("a", side="home", odds=100) for _ in range(40)]
    candidates = [{**bet("b", side="home", odds=100), "expected_value": 0.5}]
    result = gate_new_bets(
        candidates, existing, residuals, bankroll=100, limit=30,
        scenarios=1000, seed=3,
    )
    assert result["existing_risk_breach"] is True
    assert result["accepted"] == []
    assert result["decisions"][0]["reason"] == "existing_risk_breach_no_new_bets"
    assert result["risk_budget_is_hard_loss_cap"] is False


def test_cvar_gate_preserves_committed_bankroll_and_uses_integer_unit_stakes():
    residuals = [-1, 1]
    blocked = gate_new_bets(
        [{**bet("new"), "expected_value": 0.1}], [bet("old")], residuals,
        bankroll=1, limit=30, scenarios=1000,
    )
    assert blocked["accepted"] == []
    assert blocked["decisions"][0]["reason"] == "insufficient_available_bankroll"
    assert blocked["available_bankroll"] == 0
    assert blocked["risk_window_days"] == 7


def test_q_learning_is_reproducible_temporal_difference_and_abstains_on_negative_ev():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    examples = []
    for week in range(4):
        for index in range(8):
            examples.append({
                "id": f"{week}-{index}", "kickoff": start + timedelta(days=week * 7 + index),
                "american_odds": 100, "outcome": "win", "expected_value": 0.5,
            })
    first = train_q_learning(examples, episodes=1000, seed=19)
    second = train_q_learning(examples, episodes=1000, seed=19)
    assert first["algorithm"].startswith("tabular off-policy Q-learning")
    assert first["q_values"] == second["q_values"]
    assert q_learning_action(
        first, {"expected_value": 0.5}, exposed=0, remaining=8
    ) > 0
    assert q_learning_action(
        first, {"expected_value": -0.1}, exposed=0, remaining=8
    ) == 0
    assert first["action_order"] == ["abstain", "1_units", "2_units", "3_units", "4_units", "5_units"]
    assert q_learning_action(first, {"expected_value": 0.5}, exposed=0, remaining=8) > 1


def test_bankroll_gate_does_not_count_new_stakes_twice():
    candidates = [
        {**bet(str(index), mean=10, odds=100), "expected_value": 1.0}
        for index in range(3)
    ]
    result = gate_new_bets(
        candidates, [], [-1, 1], bankroll=3, limit=30, scenarios=1000,
    )
    assert len(result["accepted"]) == 3
    assert result["committed_stake_units"] == 3
    assert result["available_bankroll"] == 0


def test_q_learning_bootstraps_from_the_next_opportunity(monkeypatch):
    import market_intelligence.domain.weekly_agent as agent

    seen = []
    state = agent._state

    def capture(candidate, exposed, remaining):
        seen.append(candidate["id"])
        return state(candidate, exposed, remaining)

    monkeypatch.setattr(agent, "_state", capture)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    examples = [
        {"id": str(index), "kickoff": start + timedelta(days=index),
         "american_odds": 100, "outcome": "win", "expected_value": index / 10}
        for index in range(14)
    ]
    agent.train_q_learning(examples, episodes=1, seed=19)
    assert seen[1] == str(int(seen[0]) + 1)


def test_multiunit_same_contest_risk_and_partial_gate():
    first = {**bet("same", odds=100), "stake_units": 3}
    second = {**bet("same", market="spread", odds=100), "stake_units": 2}
    profits = joint_scenario_profits([first, second], [-1, 1], scenarios=1000)
    assert set(profits) == {-5.0, 5.0}
    assert estimate_cvar95(profits)["cvar_loss"] == 5
    proposal = {**bet("same", odds=100), "stake_units": 5, "expected_value": 1}
    limited = gate_new_bets([proposal], [first], [-1, 1], bankroll=100, limit=5, scenarios=1000)
    assert limited["accepted"][0]["stake_units"] == 2
    assert limited["committed_stake_units"] == 5
    affordable = gate_new_bets([proposal], [first], [-1, 1], bankroll=4, limit=30, scenarios=1000)
    assert affordable["decisions"][0]["stake_units"] == 1
    assert affordable["available_bankroll"] == 0


def test_old_binary_policy_cannot_be_interpreted_as_multiunit():
    old = {"status": "promoted", "state_shape": [8, 8, 8],
           "action_order": ["abstain", "one_unit"], "q_values": np.ones((8, 8, 8, 2)).tolist()}
    assert q_learning_action(old, {"expected_value": 0.5}, exposed=0, remaining=1) == 0


def test_evaluator_uses_same_unit_gate_and_multiplies_strategy_returns():
    q = np.zeros((8, 8, 8, 6))
    q[:, :, :, 3] = 1
    policy = {"status": "research_only", "state_shape": [8, 8, 8],
              "action_order": ["abstain", "1_units", "2_units", "3_units", "4_units", "5_units"],
              "q_values": q.tolist()}
    row = {**bet("same", mean=10, odds=100), "kickoff": datetime(2024, 1, 1, tzinfo=UTC),
           "actual_margin": 10, "outcome": "win", "expected_value": 0.5,
           "market_favorite": "home", "market_favorite_odds": 100}
    metrics = evaluate_paper_strategies([row], policy, [-1, 1], scenarios=1000)["strategies"]
    assert (metrics["current_benchmark"]["stake_units"], metrics["current_benchmark"]["net_profit"]) == (5, 5)
    assert (metrics["ev_allocator"]["stake_units"], metrics["ev_allocator"]["net_profit"]) == (5, 5)
    assert (metrics["q_learning"]["stake_units"], metrics["q_learning"]["net_profit"]) == (3, 3)


def _contextual_row(
    row_id, quote_time, kickoff, *, actual_margin=1, home_odds=100, away_odds=-110,
):
    return {
        "id": row_id, "canonical_contest_id": row_id,
        "quote_timestamp": quote_time, "kickoff": kickoff,
        "forecast_margin": 2.0, "actual_margin": actual_margin,
        "market": "moneyline", "p_push": 0.0,
        "side_prices": {"home": home_odds, "away": away_odds},
        "side_probabilities": {"home": 0.6, "away": 0.4},
        "side_outcomes": {
            "home": "win" if actual_margin > 0 else "loss" if actual_margin < 0 else "push",
            "away": "loss" if actual_margin > 0 else "win" if actual_margin < 0 else "push",
        },
        "american_odds": home_odds, "side": "home", "p_win": 0.6,
        "expected_value": 0.2,
    }


def test_contextual_ts_posterior_updates_are_reproducible_full_information_rewards():
    quote_time = datetime(2024, 1, 1, tzinfo=UTC)
    kickoff = quote_time + timedelta(hours=12)
    rows = [
        _contextual_row(
            "settled-win", quote_time, kickoff, actual_margin=7, home_odds=130,
        ),
        _contextual_row(
            "settled-push", quote_time, kickoff, actual_margin=0,
        ),
    ]

    first = train_contextual_ts(rows, seed=19)
    second = train_contextual_ts(rows, seed=19)

    assert compatible_contextual_ts_policy(first)
    assert first["posterior"] == second["posterior"]
    assert first["posterior"]["home"]["observations"] == 2
    assert first["posterior"]["away"]["observations"] == 2
    assert first["training"]["feedback"] == "full_information_outcome_assisted"
    assert first["status"] == "research_only"


def test_contextual_features_are_finite_normalized_and_exclude_outcomes():
    quote_time = datetime(2024, 1, 1, tzinfo=UTC)
    row = _contextual_row(
        "context", quote_time, quote_time + timedelta(days=1),
        actual_margin=-100000,
    )
    before = contextual_features(row, "home")
    row["actual_margin"] = 100000
    row["side_outcomes"] = {"home": "loss", "away": "win"}

    assert contextual_features(row, "home") == before
    assert before is not None
    assert len(before) == 9
    assert np.isfinite(before).all()
    assert all(-1 <= value <= 1 for value in before)


def test_contextual_ts_handles_pushes_missing_prices_and_invalid_artifacts():
    quote_time = datetime(2024, 1, 1, tzinfo=UTC)
    policy = train_contextual_ts([], seed=8)
    row = _contextual_row(
        "available-home", quote_time, quote_time + timedelta(days=1),
        home_odds=100, away_odds=0,
    )
    assert contextual_features(row, "home") is not None
    assert contextual_features(row, "away") is None
    assert contextual_ts_action(policy, row, rng=np.random.default_rng(42)) in {
        "home", "abstain",
    }
    broken = {**policy, "context": {**policy["context"], "features": ["postgame_score"]}}
    assert not compatible_contextual_ts_policy(broken)
    assert contextual_ts_action(broken, row) == "abstain"


def test_quote_opportunities_include_both_sides_pushes_and_skip_invalid_odds():
    start = datetime(2024, 1, 1, tzinfo=UTC)
    quote = {
        "id": "contest:book", "canonical_contest_id": "contest",
        "kickoff": start + timedelta(days=1), "quote_timestamp": start,
        "forecast_margin": 0.0, "actual_margin": 0.0,
        "home_spread": 0.0, "home_h2h_price": 100, "away_h2h_price": 0,
        "home_spread_price": -110, "away_spread_price": -110,
        "bookmaker_key": "book", "snapshot_id": 1,
    }

    opportunities = _candidate_opportunities([quote], [-1, 0, 1])

    assert {row["market"] for row in opportunities} == {"moneyline", "spread"}
    moneyline = next(row for row in opportunities if row["market"] == "moneyline")
    spread = next(row for row in opportunities if row["market"] == "spread")
    assert moneyline["side_outcomes"] == {"home": "push"}
    assert spread["side_outcomes"] == {"home": "push", "away": "push"}
    assert moneyline["side_probabilities"].keys() == {"home"}


def test_contextual_ts_waits_for_settlement_before_within_week_updates(monkeypatch):
    from market_intelligence.domain import weekly_agent as weekly_agent

    policy = train_contextual_ts([], seed=1)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    rows = [
        _contextual_row("first", start, start + timedelta(hours=2)),
        _contextual_row(
            "before-settlement", start + timedelta(days=1, hours=1),
            start + timedelta(days=1, hours=3),
        ),
        _contextual_row(
            "after-settlement", start + timedelta(days=1, hours=3),
            start + timedelta(days=2),
        ),
    ]
    seen_observations = []

    def observe(current_policy, _candidate, *, rng=None):
        seen_observations.append(current_policy["posterior"]["home"]["observations"])
        return "abstain"

    monkeypatch.setattr(weekly_agent, "contextual_ts_action", observe)
    decisions = contextual_ts_evaluation_actions(rows, policy, seed=5)

    assert seen_observations == [0, 0, 1]
    assert set(decisions.values()) == {"abstain"}


def test_contextual_and_q_selectors_share_the_independent_unit_and_risk_gate():
    from market_intelligence.domain import weekly_agent as weekly_agent

    start = datetime(2024, 1, 1, tzinfo=UTC)
    policy = train_contextual_ts([], seed=9)
    policy["posterior"]["home"]["natural_mean"][0] = 100.0
    policy["posterior"]["away"]["natural_mean"][0] = -100.0
    q_values = np.zeros((8, 8, 8, 6), dtype=np.float64)
    q_values[:, :, :, 3] = 1.0
    q_policy = {
        "status": "research_only", "state_shape": [8, 8, 8],
        "action_order": weekly_agent.ACTION_ORDER, "q_values": q_values.tolist(),
    }
    row = _contextual_row(
        "fair-contest", start, start + timedelta(days=2), actual_margin=10,
    )
    row.update({
        "forecast_margin": 10.0, "market_favorite": "home",
        "market_favorite_odds": 100, "baseline_pick": "home", "baseline_odds": 100,
        "expected_value": 0.5, "outcome": "win",
    })

    strategies = evaluate_paper_strategies(
        [row], q_policy, [-1, 1], contextual_policy=policy,
        seed=3, scenarios=1000,
    )["strategies"]

    assert strategies["q_learning_matched"]["stake_units"] == 5
    assert strategies["linear_contextual_ts"]["stake_units"] == 5
    assert strategies["q_learning_matched"]["stake_allocator"] \
        == strategies["linear_contextual_ts"]["stake_allocator"]
    assert strategies["linear_contextual_ts"]["full_information_outcome_assisted"] is True
    assert strategies["q_learning"]["stake_units"] == 3


def test_training_splits_by_contest_and_evaluates_all_books_under_shared_selectors():
    start = datetime(2023, 8, 1, tzinfo=UTC)
    forecasts, quotes = [], []
    for index in range(350):
        kickoff = start + timedelta(days=index)
        contest = f"contest-{index}"
        margin = 7 if index % 2 else -7
        forecasts.append({
            "game_id": contest, "canonical_contest_id": contest, "kickoff": kickoff,
            "forecast_margin": 2.0 if index % 3 else -2.0,
            "actual_margin": margin, "home_spread": -2.5,
            "home_h2h_price": -110, "away_h2h_price": -110,
            "home_spread_price": -110, "away_spread_price": -110,
        })
        for book_index, book in enumerate(("book-a", "book-b")):
            quotes.append({
                "canonical_contest_id": contest, "commence_time": kickoff,
                "snapshot_timestamp": kickoff - timedelta(hours=book_index + 1),
                "quote_source_kickoff": kickoff, "bookmaker_key": book,
                "snapshot_id": index * 2 + book_index,
                "home_spread": -2.5, "away_spread": 2.5,
                "home_spread_price": -110, "away_spread_price": -110,
                "home_h2h_price": -110, "away_h2h_price": -110,
            })

    result = build_training_result(forecasts, quotes, seed=17, episodes=5)

    assert result["walk_forward_forecasts"] == 350
    assert result["quote_opportunities"] == 700
    assert result["training_contests"] == 245
    assert result["heldout_contests"] == 105
    assert result["heldout_quote_opportunities"] == 210
    assert result["evaluation"]["evaluation_contests"] == 105
    assert result["contextual_ts_policy"]["training"]["feedback"] \
        == "full_information_outcome_assisted"
    assert result["contextual_ts_promotion"]["status"] == "research_only"
    assert result["contextual_ts_promotion"]["gates"]["untouched_temporal_test_data_available"] is False
    assert set(result["evaluation"]["strategies"]) >= {
        "q_learning_matched", "linear_contextual_ts", "ev_allocator",
    }
