-- Manual migration, after 007. Never run from application startup.
BEGIN;
CREATE TABLE market_intel.gameplan_previews (
    preview_id UUID PRIMARY KEY,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    expires_at TIMESTAMPTZ NOT NULL,
    payload JSONB NOT NULL
);
CREATE TABLE market_intel.gameplans (
    plan_id UUID PRIMARY KEY,
    parent_plan_id UUID REFERENCES market_intel.gameplans(plan_id),
    preview_id UUID NOT NULL REFERENCES market_intel.gameplan_previews(preview_id),
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    name TEXT NOT NULL CHECK (length(btrim(name)) BETWEEN 1 AND 120),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    payload JSONB NOT NULL,
    UNIQUE (created_by, idempotency_key)
);
CREATE INDEX gameplan_preview_owner ON market_intel.gameplan_previews(created_by, created_at DESC);
CREATE INDEX gameplan_owner_created ON market_intel.gameplans(created_by, created_at DESC);
CREATE INDEX gameplan_parent ON market_intel.gameplans(parent_plan_id);
-- The runtime must not need UPDATE privileges on source data just to lock it.
-- Owned by the migration administrator; grant EXECUTE only to the API writer.
CREATE FUNCTION market_intel.gameplan_lock_sources() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    LOCK TABLE game_tracker.games, game_tracker.market_snapshots,
        market_intel.game_replay_projections IN SHARE MODE;
END;
$$;
REVOKE ALL ON FUNCTION market_intel.gameplan_lock_sources() FROM PUBLIC;
CREATE FUNCTION market_intel.reject_gameplan_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Gameplan snapshots are immutable';
END;
$$;
CREATE TRIGGER immutable_gameplan_preview BEFORE UPDATE OR DELETE
ON market_intel.gameplan_previews FOR EACH ROW EXECUTE FUNCTION market_intel.reject_gameplan_mutation();
CREATE TRIGGER immutable_gameplan BEFORE UPDATE OR DELETE
ON market_intel.gameplans FOR EACH ROW EXECUTE FUNCTION market_intel.reject_gameplan_mutation();
COMMIT;
