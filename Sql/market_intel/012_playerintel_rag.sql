BEGIN;

-- Retain tombstones after a signal refresh so obsolete external files can be removed.
CREATE TABLE IF NOT EXISTS market_intel.playerintel_rag_files (
    signal_id UUID PRIMARY KEY,
    corpus_name TEXT NOT NULL,
    source_uri TEXT NOT NULL UNIQUE,
    rag_file_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    indexed_at TIMESTAMPTZ
);

-- Cross-replica subscriber request budget; no questions or conversation text are stored.
CREATE TABLE IF NOT EXISTS market_intel.askmike_usage (
    subscriber_key TEXT PRIMARY KEY,
    window_start TIMESTAMPTZ NOT NULL,
    requests INTEGER NOT NULL CHECK (requests > 0)
);

-- Grants are manual: reader SELECT on the registry, SELECT/INSERT/UPDATE on usage;
-- sync job SELECT/INSERT/UPDATE/DELETE on the registry. No IAM grants are created here.
COMMIT;
