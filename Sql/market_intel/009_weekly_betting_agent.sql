-- Apply manually after 008. The live service never applies schema changes.
BEGIN;

CREATE TABLE market_intel.betting_agent_portfolios (
    portfolio_id UUID PRIMARY KEY,
    owner TEXT NOT NULL UNIQUE,
    initial_bankroll NUMERIC(10,2) NOT NULL DEFAULT 100.00
        CHECK (initial_bankroll = 100.00),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE market_intel.betting_agent_recommendations (
    recommendation_id UUID PRIMARY KEY,
    portfolio_id UUID NOT NULL REFERENCES market_intel.betting_agent_portfolios(portfolio_id),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    payload JSONB NOT NULL,
    risk_model JSONB NOT NULL,
    UNIQUE (created_by, idempotency_key)
);

CREATE TABLE market_intel.betting_agent_approvals (
    approval_id UUID PRIMARY KEY,
    portfolio_id UUID NOT NULL REFERENCES market_intel.betting_agent_portfolios(portfolio_id),
    recommendation_id UUID NOT NULL
        REFERENCES market_intel.betting_agent_recommendations(recommendation_id),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    payload JSONB NOT NULL,
    UNIQUE (created_by, idempotency_key)
);

CREATE TABLE market_intel.betting_agent_paper_bets (
    bet_id UUID PRIMARY KEY,
    approval_id UUID NOT NULL REFERENCES market_intel.betting_agent_approvals(approval_id),
    recommendation_id UUID NOT NULL
        REFERENCES market_intel.betting_agent_recommendations(recommendation_id),
    portfolio_id UUID NOT NULL REFERENCES market_intel.betting_agent_portfolios(portfolio_id),
    row_key TEXT NOT NULL,
    canonical_contest_id TEXT NOT NULL,
    kickoff TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    payload JSONB NOT NULL,
    UNIQUE (portfolio_id, row_key),
    UNIQUE (recommendation_id, row_key)
);

CREATE INDEX betting_agent_recommendation_owner
    ON market_intel.betting_agent_recommendations(created_by, created_at DESC);
CREATE INDEX betting_agent_approval_portfolio
    ON market_intel.betting_agent_approvals(portfolio_id, created_at DESC);
CREATE INDEX betting_agent_bet_portfolio_kickoff
    ON market_intel.betting_agent_paper_bets(portfolio_id, kickoff);
CREATE INDEX betting_agent_bet_contest
    ON market_intel.betting_agent_paper_bets(canonical_contest_id);

CREATE FUNCTION market_intel.reject_betting_agent_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Betting agent records are immutable';
END;
$$;

CREATE TRIGGER immutable_betting_agent_portfolio
BEFORE UPDATE OR DELETE ON market_intel.betting_agent_portfolios
FOR EACH ROW EXECUTE FUNCTION market_intel.reject_betting_agent_mutation();
CREATE TRIGGER immutable_betting_agent_recommendation
BEFORE UPDATE OR DELETE ON market_intel.betting_agent_recommendations
FOR EACH ROW EXECUTE FUNCTION market_intel.reject_betting_agent_mutation();
CREATE TRIGGER immutable_betting_agent_approval
BEFORE UPDATE OR DELETE ON market_intel.betting_agent_approvals
FOR EACH ROW EXECUTE FUNCTION market_intel.reject_betting_agent_mutation();
CREATE TRIGGER immutable_betting_agent_paper_bet
BEFORE UPDATE OR DELETE ON market_intel.betting_agent_paper_bets
FOR EACH ROW EXECUTE FUNCTION market_intel.reject_betting_agent_mutation();

COMMENT ON TABLE market_intel.betting_agent_portfolios IS
    'One immutable $100 paper bankroll per authenticated owner; no real-money execution.';
COMMENT ON TABLE market_intel.betting_agent_recommendations IS
    'Immutable dated recommendations and risk snapshots; daily requests share the same portfolio.';
COMMENT ON TABLE market_intel.betting_agent_approvals IS
    'Explicit authenticated human paper approvals; idempotent and all-or-nothing.';
COMMENT ON TABLE market_intel.betting_agent_paper_bets IS
    'Immutable paper exposures, each 1–5 $1 units frozen in payload; the action bound is not a risk guarantee. No live execution.';

COMMIT;
