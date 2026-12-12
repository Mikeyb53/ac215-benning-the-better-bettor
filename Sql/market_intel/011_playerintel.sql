BEGIN;

-- Separate publication policy: never auto-approve the manually reviewed injury_signals.
CREATE TABLE IF NOT EXISTS market_intel.playerintel_articles (
    article_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_url TEXT NOT NULL UNIQUE CHECK (
        source_url LIKE 'https://collegefootballnews.com/%'
        OR source_url LIKE 'https://www.collegefootballnews.com/%'
    ),
    feed_url TEXT NOT NULL DEFAULT 'https://collegefootballnews.com/feed'
        CHECK (feed_url = 'https://collegefootballnews.com/feed'),
    title TEXT NOT NULL,
    content_sha256 TEXT NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
    processing_status TEXT NOT NULL CHECK (processing_status IN ('processing', 'completed', 'failed')),
    claim_token UUID NOT NULL,
    lease_until TIMESTAMPTZ NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    error_code TEXT,
    attempts INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS market_intel.playerintel_signals (
    signal_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    article_id UUID NOT NULL REFERENCES market_intel.playerintel_articles(article_id) ON DELETE CASCADE,
    player_name TEXT NOT NULL CHECK (length(btrim(player_name)) > 0),
    team_name TEXT,
    affected_game_date DATE,
    status_normalized TEXT NOT NULL CHECK (
        status_normalized IN ('out', 'doubtful', 'questionable', 'probable', 'available', 'unknown')
    ),
    claim_state TEXT NOT NULL CHECK (claim_state IN ('confirmed', 'reported', 'unclear')),
    confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    game_link_status TEXT NOT NULL CHECK (game_link_status IN ('unresolved', 'not_stated')),
    evidence_quote TEXT NOT NULL CHECK (length(evidence_quote) BETWEEN 1 AND 240),
    observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    review_status TEXT NOT NULL DEFAULT 'approved' CHECK (review_status IN ('approved', 'rejected')),
    approval_policy TEXT NOT NULL DEFAULT 'cfb-feed-auto-v1' CHECK (approval_policy = 'cfb-feed-auto-v1')
);

CREATE INDEX IF NOT EXISTS playerintel_signals_public_idx
    ON market_intel.playerintel_signals (observed_at DESC, signal_id)
    WHERE review_status = 'approved';
CREATE INDEX IF NOT EXISTS playerintel_signals_player_idx
    ON market_intel.playerintel_signals (lower(btrim(player_name)), lower(btrim(team_name)));

-- DBA must grant reader SELECT and job SELECT/INSERT/UPDATE/DELETE as appropriate.
-- No existing IAM identity is granted new privileges automatically.
COMMIT;
