-- Run manually after the game_tracker and market_intel migrations.
-- Requires pgvector and a configured google_ml.embedding(text, text) function
-- with permission to call text-embedding-004 and return 768-dimensional vectors.
-- Embedding generation makes external model calls and may incur charges.
-- All names use the same model; changing models requires rebuilding embeddings.
-- This script refreshes lookup suggestions, not injury_signals or games.
BEGIN;

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS google_ml_integration CASCADE;

-- Serialize refreshes so a concurrent run cannot overwrite a newer lookup.
SELECT pg_advisory_xact_lock(473303516748001::bigint);

CREATE TABLE IF NOT EXISTS market_intel.game_team_embeddings (
    team_id BIGSERIAL PRIMARY KEY,
    team_name TEXT UNIQUE NOT NULL CHECK (length(btrim(team_name)) > 0),
    embedding_model TEXT NOT NULL DEFAULT 'text-embedding-004'
        CHECK (embedding_model = 'text-embedding-004'),
    embedding vector(768),
    embedded_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS market_intel.signal_team_embeddings (
    team_name TEXT PRIMARY KEY CHECK (length(btrim(team_name)) > 0),
    embedding_model TEXT NOT NULL DEFAULT 'text-embedding-004'
        CHECK (embedding_model = 'text-embedding-004'),
    embedding vector(768),
    embedded_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS market_intel.team_name_lookup (
    signal_team_name TEXT NOT NULL
        REFERENCES market_intel.signal_team_embeddings(team_name),
    candidate_rank INTEGER NOT NULL CHECK (candidate_rank BETWEEN 1 AND 3),
    game_team_id BIGINT NOT NULL
        REFERENCES market_intel.game_team_embeddings(team_id),
    cosine_similarity DOUBLE PRECISION NOT NULL,
    prefix_match_count INTEGER NOT NULL CHECK (prefix_match_count >= 0),
    match_method TEXT NOT NULL
        CHECK (match_method IN ('unique_prefix', 'nearest_neighbor')),
    review_status TEXT NOT NULL
        CHECK (review_status IN ('auto_accepted', 'pending')),
    refreshed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (signal_team_name, candidate_rank),
    UNIQUE (signal_team_name, game_team_id),
    CHECK (
        (match_method = 'unique_prefix' AND review_status = 'auto_accepted'
            AND prefix_match_count = 1 AND candidate_rank = 1)
        OR (match_method = 'nearest_neighbor' AND review_status = 'pending'
            AND prefix_match_count <> 1)
    )
);

-- Trim surrounding whitespace, but preserve case for the requested prefix rule.
CREATE TEMP TABLE current_game_team_names ON COMMIT DROP AS
SELECT DISTINCT btrim(home_team) AS team_name
FROM game_tracker.games
WHERE sport_key = 'americanfootball_ncaaf' AND length(btrim(home_team)) > 0
UNION
SELECT DISTINCT btrim(away_team) AS team_name
FROM game_tracker.games
WHERE sport_key = 'americanfootball_ncaaf' AND length(btrim(away_team)) > 0;

CREATE TEMP TABLE current_signal_team_names ON COMMIT DROP AS
SELECT DISTINCT btrim(team_name) AS team_name
FROM market_intel.injury_signals
WHERE team_name IS NOT NULL AND length(btrim(team_name)) > 0;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM current_game_team_names) THEN
        RAISE EXCEPTION 'No NCAAF reference team names exist in game_tracker.games.';
    END IF;
END
$$;

INSERT INTO market_intel.game_team_embeddings (team_name)
SELECT team_name FROM current_game_team_names
ON CONFLICT (team_name) DO NOTHING;

INSERT INTO market_intel.signal_team_embeddings (team_name)
SELECT team_name FROM current_signal_team_names
ON CONFLICT (team_name) DO NOTHING;

-- Reuse stored embeddings on subsequent runs; only new/unembedded names cost calls.
UPDATE market_intel.game_team_embeddings AS reference
SET embedding = google_ml.embedding('text-embedding-004', reference.team_name)::vector,
    embedded_at = now()
FROM current_game_team_names AS current_name
WHERE reference.team_name = current_name.team_name AND reference.embedding IS NULL;

UPDATE market_intel.signal_team_embeddings AS signal
SET embedding = google_ml.embedding('text-embedding-004', signal.team_name)::vector,
    embedded_at = now()
FROM current_signal_team_names AS current_name
WHERE signal.team_name = current_name.team_name AND signal.embedding IS NULL;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM market_intel.game_team_embeddings AS reference
        JOIN current_game_team_names USING (team_name)
        WHERE reference.embedding IS NULL OR vector_norm(reference.embedding) = 0
    ) OR EXISTS (
        SELECT 1
        FROM market_intel.signal_team_embeddings AS signal
        JOIN current_signal_team_names USING (team_name)
        WHERE signal.embedding IS NULL OR vector_norm(signal.embedding) = 0
    ) THEN
        RAISE EXCEPTION 'Embedding generation returned a missing or zero-length vector.';
    END IF;
END
$$;

-- Derived suggestions are replaced on every run; do not store human decisions here.
-- Historical embedding cache rows remain, but only current names participate.
DELETE FROM market_intel.team_name_lookup;

WITH reference_teams AS (
    SELECT reference.team_id, reference.team_name, reference.embedding
    FROM market_intel.game_team_embeddings AS reference
    JOIN current_game_team_names USING (team_name)
),
signal_teams AS (
    SELECT signal.team_name, signal.embedding
    FROM market_intel.signal_team_embeddings AS signal
    JOIN current_signal_team_names USING (team_name)
),
prefix_matches AS (
    SELECT signal.team_name, count(reference.team_id)::integer AS prefix_match_count,
           min(reference.team_id) AS unique_prefix_team_id
    FROM signal_teams AS signal
    LEFT JOIN reference_teams AS reference
      ON signal.team_name = left(reference.team_name, length(signal.team_name))
    GROUP BY signal.team_name
)
INSERT INTO market_intel.team_name_lookup (
    signal_team_name, candidate_rank, game_team_id, cosine_similarity,
    prefix_match_count, match_method, review_status
)
SELECT signal.team_name,
       row_number() OVER (
           PARTITION BY signal.team_name ORDER BY candidate.distance, candidate.team_id
       )::integer,
       candidate.team_id,
       1 - candidate.distance,
       prefix.prefix_match_count,
       CASE WHEN prefix.prefix_match_count = 1
            THEN 'unique_prefix' ELSE 'nearest_neighbor' END,
       CASE WHEN prefix.prefix_match_count = 1
            THEN 'auto_accepted' ELSE 'pending' END
FROM signal_teams AS signal
JOIN prefix_matches AS prefix USING (team_name)
CROSS JOIN LATERAL (
    SELECT reference.team_id, reference.embedding <=> signal.embedding AS distance
    FROM reference_teams AS reference
    WHERE prefix.prefix_match_count <> 1
       OR reference.team_id = prefix.unique_prefix_team_id
    ORDER BY reference.embedding <=> signal.embedding, reference.team_id
    LIMIT CASE WHEN prefix.prefix_match_count = 1 THEN 1 ELSE 3 END
) AS candidate;

COMMIT;

-- Similarity is a ranking score, not a probability that the match is correct.
SELECT lookup.signal_team_name, reference.team_name AS game_team_name,
       lookup.candidate_rank, lookup.cosine_similarity, lookup.prefix_match_count,
       lookup.match_method, lookup.review_status, lookup.refreshed_at
FROM market_intel.team_name_lookup AS lookup
JOIN market_intel.game_team_embeddings AS reference
  ON reference.team_id = lookup.game_team_id
ORDER BY lookup.signal_team_name, lookup.candidate_rank;

-- Create a view for the top-ranked team alias matches
CREATE view market_intel.team_alias AS
SELECT lookup.signal_team_name, reference.team_name AS game_team_name,
       lookup.candidate_rank, lookup.cosine_similarity, lookup.prefix_match_count,
       lookup.match_method, lookup.review_status, lookup.refreshed_at
FROM market_intel.team_name_lookup AS lookup
JOIN market_intel.game_team_embeddings AS reference
  ON reference.team_id = lookup.game_team_id
WHERE lookup.candidate_rank = 1
ORDER BY lookup.signal_team_name, lookup.candidate_rank;

-- Gameday projection moved to the corrected, independently applicable
-- Sql/market_intel/002_gameday_intel.sql migration. Do not recreate the old
-- team/date-based view here: it collapses game identity and multiplies
-- independent injury joins across bookmaker snapshots.