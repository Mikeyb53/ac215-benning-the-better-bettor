-- Immutable pre-kickoff projection captures and reproducible game replay artifacts.
-- Apply manually after 001_initial_schema.sql and 002_gameday_intel.sql.
BEGIN;

CREATE TABLE market_intel.game_replay_projections (
    projection_id BIGSERIAL PRIMARY KEY,
    game_id VARCHAR(64) NOT NULL REFERENCES game_tracker.games(game_id),
    phase TEXT NOT NULL CHECK (phase IN ('initial', 'odds', 'final')),
    generated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    as_of TIMESTAMPTZ NOT NULL,
    scheduled_kickoff TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('succeeded', 'insufficient_data', 'failed')),
    status_reason TEXT,
    model_version TEXT NOT NULL,
    model_config_hash CHAR(64) NOT NULL,
    training_data_hash CHAR(64) NOT NULL,
    training_data_snapshot JSONB NOT NULL DEFAULT '[]'::jsonb,
    training_games INTEGER NOT NULL CHECK (training_games >= 0),
    forecast JSONB,
    source_quote_id BIGINT REFERENCES game_tracker.market_snapshots(snapshot_id),
    CHECK (generated_at < scheduled_kickoff),
    CHECK (as_of <= generated_at),
    CHECK ((phase = 'odds') = (source_quote_id IS NOT NULL)),
    CHECK ((status = 'succeeded') = (forecast IS NOT NULL))
);

CREATE UNIQUE INDEX game_replay_initial_once
    ON market_intel.game_replay_projections(game_id, scheduled_kickoff)
    WHERE phase = 'initial' AND status IN ('succeeded', 'insufficient_data');
CREATE UNIQUE INDEX game_replay_final_once
    ON market_intel.game_replay_projections(game_id, scheduled_kickoff)
    WHERE phase = 'final' AND status IN ('succeeded', 'insufficient_data');
CREATE UNIQUE INDEX game_replay_odds_once
    ON market_intel.game_replay_projections(game_id, scheduled_kickoff, source_quote_id)
    WHERE phase = 'odds' AND status IN ('succeeded', 'insufficient_data');
CREATE INDEX game_replay_projection_asof
    ON market_intel.game_replay_projections(game_id, generated_at DESC, projection_id DESC);

CREATE TABLE market_intel.game_replay_capture_failures (
    attempt_id BIGSERIAL PRIMARY KEY,
    game_id VARCHAR(64) NOT NULL REFERENCES game_tracker.games(game_id),
    phase TEXT NOT NULL CHECK (phase IN ('initial', 'odds', 'final')),
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    scheduled_kickoff TIMESTAMPTZ NOT NULL,
    source_quote_id BIGINT REFERENCES game_tracker.market_snapshots(snapshot_id),
    error_category TEXT NOT NULL,
    CHECK ((phase = 'odds') = (source_quote_id IS NOT NULL))
);
CREATE INDEX game_replay_capture_failures_game
    ON market_intel.game_replay_capture_failures(game_id, attempted_at DESC);

CREATE TABLE market_intel.game_replay_runs (
    run_id UUID PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    requested_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    queued_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    cursor_snapshot_id BIGINT NOT NULL DEFAULT 0,
    ledger_rows BIGINT NOT NULL DEFAULT 0 CHECK (ledger_rows >= 0),
    settings JSONB NOT NULL,
    error_category TEXT,
    summary JSONB,
    CHECK (
        (status IN ('queued', 'running') AND finished_at IS NULL)
        OR (status IN ('completed', 'failed') AND finished_at IS NOT NULL)
    )
);
CREATE INDEX game_replay_run_queue ON market_intel.game_replay_runs(queued_at, created_at, run_id)
    WHERE status = 'queued';

CREATE TABLE market_intel.game_replay_ledger (
    ledger_id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES market_intel.game_replay_runs(run_id),
    game_id VARCHAR(64) NOT NULL REFERENCES game_tracker.games(game_id),
    snapshot_id BIGINT NOT NULL REFERENCES game_tracker.market_snapshots(snapshot_id),
    bookmaker_key VARCHAR(50) NOT NULL,
    market_type TEXT NOT NULL CHECK (market_type IN ('moneyline', 'spread')),
    quote_timestamp TIMESTAMPTZ NOT NULL,
    scheduled_kickoff TIMESTAMPTZ NOT NULL,
    projection_id BIGINT REFERENCES market_intel.game_replay_projections(projection_id),
    projection_generated_at TIMESTAMPTZ,
    projection_as_of TIMESTAMPTZ,
    model_version TEXT,
    model_config_hash CHAR(64),
    training_data_hash CHAR(64),
    model_forecast JSONB,
    home_spread DOUBLE PRECISION,
    away_spread DOUBLE PRECISION,
    home_h2h_price INTEGER,
    away_h2h_price INTEGER,
    home_spread_price INTEGER,
    away_spread_price INTEGER,
    model_pick TEXT,
    model_odds INTEGER,
    baseline_pick TEXT,
    baseline_odds INTEGER,
    actual_home_score INTEGER,
    actual_away_score INTEGER,
    actual_completed BOOLEAN NOT NULL DEFAULT FALSE,
    settlement_note TEXT NOT NULL,
    market_implied_margin DOUBLE PRECISION,
    model_market_edge DOUBLE PRECISION,
    model_status TEXT NOT NULL CHECK (model_status IN ('no_wager', 'pending', 'win', 'loss', 'push', 'unresolved_tie', 'invalid_price')),
    model_profit NUMERIC(18, 8),
    baseline_status TEXT NOT NULL CHECK (baseline_status IN ('no_wager', 'pending', 'win', 'loss', 'push', 'unresolved_tie', 'invalid_price')),
    baseline_profit NUMERIC(18, 8),
    CHECK (quote_timestamp < scheduled_kickoff),
    UNIQUE (run_id, snapshot_id, market_type)
);
CREATE INDEX game_replay_ledger_game ON market_intel.game_replay_ledger(game_id, quote_timestamp);
CREATE INDEX game_replay_ledger_run ON market_intel.game_replay_ledger(run_id, quote_timestamp, ledger_id);

CREATE FUNCTION market_intel.reject_game_replay_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'game replay projection and ledger records are immutable';
END;
$$;
CREATE TRIGGER game_replay_projection_immutable
    BEFORE UPDATE OR DELETE ON market_intel.game_replay_projections
    FOR EACH ROW EXECUTE FUNCTION market_intel.reject_game_replay_mutation();
CREATE TRIGGER game_replay_ledger_immutable
    BEFORE UPDATE OR DELETE ON market_intel.game_replay_ledger
    FOR EACH ROW EXECUTE FUNCTION market_intel.reject_game_replay_mutation();
CREATE TRIGGER game_replay_failure_immutable
    BEFORE UPDATE OR DELETE ON market_intel.game_replay_capture_failures
    FOR EACH ROW EXECUTE FUNCTION market_intel.reject_game_replay_mutation();

COMMENT ON TABLE market_intel.game_replay_projections IS
    'Immutable pre-kickoff ridge forecast versions, cutoffs and score-only reproducibility snapshots; no news content.';
COMMENT ON TABLE market_intel.game_replay_ledger IS
    'One immutable row per run, quote snapshot and market; repeated snapshots are separate $1 observations.';
COMMENT ON TABLE market_intel.game_replay_capture_failures IS
    'Immutable, timestamped capture failure audit rows, including kickoff-boundary failures that cannot be forecasts.';
COMMENT ON COLUMN market_intel.game_replay_ledger.settlement_note IS
    'Actuals use the currently stored final score revision; historical score revisions are not reconstructed.';

COMMIT;
