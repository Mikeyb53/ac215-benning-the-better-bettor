-- Add auditable hybrid forecast provenance without rewriting prior ledger outcomes.
-- Apply manually after 001_initial_schema.sql through 005_overnight_contests.sql.
-- New nullable ledger metadata leaves existing immutable rows and run summaries untouched.
BEGIN;

CREATE TABLE market_intel.game_replay_training_snapshots (
    training_snapshot_id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES market_intel.game_replay_runs(run_id),
    training_data_hash CHAR(64) NOT NULL,
    model_version TEXT NOT NULL,
    model_config_hash CHAR(64) NOT NULL,
    data_vintage_policy TEXT NOT NULL CHECK (
        data_vintage_policy IN (
            'recorded_capture_snapshot', 'point_in_time_score_updates',
            'current_revision_backtest'
        )
    ),
    training_games INTEGER NOT NULL CHECK (training_games >= 0),
    training_data_snapshot JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (
        run_id, training_data_hash, data_vintage_policy, model_version, model_config_hash
    )
);

ALTER TABLE market_intel.game_replay_ledger
    ADD COLUMN forecast_origin TEXT,
    ADD COLUMN forecast_status_reason TEXT,
    ADD COLUMN reconstructed_at TIMESTAMPTZ,
    ADD COLUMN source_cutoff TIMESTAMPTZ,
    ADD COLUMN data_vintage_policy TEXT,
    ADD COLUMN training_snapshot_id BIGINT
        REFERENCES market_intel.game_replay_training_snapshots(training_snapshot_id),
    ADD COLUMN training_games INTEGER;

ALTER TABLE market_intel.game_replay_ledger
    ADD CONSTRAINT game_replay_ledger_forecast_origin_check
        CHECK (forecast_origin IS NULL OR
               forecast_origin IN ('recorded', 'reconstructed', 'unavailable')),
    ADD CONSTRAINT game_replay_ledger_vintage_policy_check
        CHECK (data_vintage_policy IS NULL OR data_vintage_policy IN (
            'recorded_capture_snapshot',
            'point_in_time_score_updates',
            'current_revision_backtest',
            'unavailable',
            'legacy_unspecified'
        )),
    ADD CONSTRAINT game_replay_ledger_source_cutoff_check
        CHECK (source_cutoff IS NULL OR source_cutoff <= quote_timestamp),
    ADD CONSTRAINT game_replay_ledger_origin_provenance_check
        CHECK (
            forecast_origin IS NULL
            OR (forecast_origin = 'recorded'
             AND projection_id IS NOT NULL
             AND model_forecast IS NOT NULL
             AND reconstructed_at IS NULL
             AND training_snapshot_id IS NOT NULL)
            OR (forecast_origin = 'reconstructed'
                AND projection_id IS NULL
                AND reconstructed_at IS NOT NULL
                AND model_forecast IS NOT NULL
                AND training_snapshot_id IS NOT NULL
                AND data_vintage_policy = 'current_revision_backtest')
            OR (forecast_origin = 'unavailable'
                AND projection_id IS NULL
                AND model_forecast IS NULL
                AND (
                    (data_vintage_policy = 'current_revision_backtest'
                     AND reconstructed_at IS NOT NULL
                     AND training_snapshot_id IS NOT NULL)
                    OR (data_vintage_policy IN ('unavailable', 'legacy_unspecified')
                        AND reconstructed_at IS NULL
                        AND training_snapshot_id IS NULL)
                ))
        );

CREATE INDEX game_replay_ledger_origin
    ON market_intel.game_replay_ledger(run_id, forecast_origin, model_status);
CREATE INDEX game_replay_training_snapshot_run
    ON market_intel.game_replay_training_snapshots(run_id, created_at);

CREATE FUNCTION market_intel.reject_game_replay_training_snapshot_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'game replay training snapshots are immutable';
END;
$$;
CREATE TRIGGER game_replay_training_snapshot_immutable
    BEFORE UPDATE OR DELETE ON market_intel.game_replay_training_snapshots
    FOR EACH ROW EXECUTE FUNCTION market_intel.reject_game_replay_training_snapshot_mutation();

COMMENT ON COLUMN market_intel.game_replay_ledger.forecast_origin IS
    'Recorded eligible capture, replay-only reconstruction, or unavailable; never conflates live captures with reconstructed rows.';
COMMENT ON COLUMN market_intel.game_replay_ledger.reconstructed_at IS
    'Actual reconstruction computation time; it is never backdated to quote_timestamp.';
COMMENT ON COLUMN market_intel.game_replay_ledger.source_cutoff IS
    'Quote timestamp used as the reconstruction source cutoff.';
COMMENT ON COLUMN market_intel.game_replay_ledger.data_vintage_policy IS
    'Reconstructed rows use current score revisions and a conservative 24-hour kickoff guard; not historical score-vintage proof.';
COMMENT ON COLUMN market_intel.game_replay_ledger.training_snapshot_id IS
    'Training snapshot is stored once per run/hash in game_replay_training_snapshots; this row stores its foreign key.';
COMMENT ON TABLE market_intel.game_replay_training_snapshots IS
    'Deduplicated immutable score-only training vintages for reconstructed replay forecasts.';

COMMIT;
