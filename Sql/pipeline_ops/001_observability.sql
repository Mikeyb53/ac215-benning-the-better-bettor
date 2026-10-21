BEGIN;

CREATE SCHEMA IF NOT EXISTS pipeline_ops;
REVOKE ALL ON SCHEMA pipeline_ops FROM PUBLIC;

CREATE TABLE IF NOT EXISTS pipeline_ops.runs (
    run_id UUID PRIMARY KEY,
    pipeline TEXT NOT NULL CHECK (pipeline IN ('odds', 'scores')),
    scheduled_for TIMESTAMPTZ NOT NULL,
    target_timestamp TIMESTAMPTZ,
    trigger TEXT NOT NULL DEFAULT 'manual' CHECK (trigger IN ('scheduled', 'manual')),
    started_at TIMESTAMPTZ NOT NULL,
    finished_at TIMESTAMPTZ,
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'skipped', 'failed')),
    skip_reason TEXT,
    error_category TEXT,
    metrics JSONB NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(metrics) = 'object'),
    image_version TEXT,
    CHECK (
        (status = 'running' AND finished_at IS NULL)
        OR (status <> 'running' AND finished_at IS NOT NULL AND finished_at >= started_at)
    )
);
CREATE INDEX IF NOT EXISTS runs_pipeline_started_idx
    ON pipeline_ops.runs (pipeline, started_at DESC);
CREATE INDEX IF NOT EXISTS runs_started_idx ON pipeline_ops.runs (started_at DESC);
CREATE INDEX IF NOT EXISTS runs_pipeline_slot_idx
    ON pipeline_ops.runs (pipeline, scheduled_for DESC);

CREATE TABLE IF NOT EXISTS pipeline_ops.host_observations (
    observation_id BIGSERIAL PRIMARY KEY,
    observed_at TIMESTAMPTZ NOT NULL,
    source TEXT NOT NULL,
    details JSONB NOT NULL CHECK (jsonb_typeof(details) = 'object')
);
CREATE INDEX IF NOT EXISTS host_observed_idx
    ON pipeline_ops.host_observations (observed_at DESC);

-- These non-login roles must be granted to actual runtime identities by an admin.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pipeline_ops_writer') THEN
        CREATE ROLE pipeline_ops_writer NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pipeline_ops_reader') THEN
        CREATE ROLE pipeline_ops_reader NOLOGIN;
    END IF;
END $$;
GRANT USAGE ON SCHEMA pipeline_ops TO pipeline_ops_writer, pipeline_ops_reader;
GRANT SELECT, INSERT, UPDATE ON pipeline_ops.runs TO pipeline_ops_writer;
GRANT INSERT ON pipeline_ops.host_observations TO pipeline_ops_writer;
GRANT USAGE, SELECT ON SEQUENCE pipeline_ops.host_observations_observation_id_seq
    TO pipeline_ops_writer;
GRANT SELECT ON ALL TABLES IN SCHEMA pipeline_ops TO pipeline_ops_reader;
GRANT USAGE ON SCHEMA game_tracker TO pipeline_ops_reader;
GRANT SELECT ON game_tracker.games, game_tracker.scores,
    game_tracker.market_snapshots TO pipeline_ops_reader;

-- Supports the bounded live-game gate and latest-snapshot coverage queries.
CREATE INDEX IF NOT EXISTS games_sport_commence_ops_idx
    ON game_tracker.games (sport_key, commence_time);
CREATE INDEX IF NOT EXISTS snapshots_timestamp_ops_idx
    ON game_tracker.market_snapshots (snapshot_timestamp DESC);

COMMIT;
