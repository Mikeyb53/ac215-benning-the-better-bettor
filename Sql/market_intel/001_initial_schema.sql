BEGIN;

CREATE SCHEMA IF NOT EXISTS market_intel;

CREATE TABLE IF NOT EXISTS market_intel.news_documents (
    document_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    logical_document_id UUID NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    is_current BOOLEAN NOT NULL DEFAULT TRUE,
    source_kind TEXT NOT NULL CHECK (source_kind IN ('url', 'upload')),
    canonical_url TEXT,
    source_url TEXT,
    publisher TEXT,
    title TEXT,
    published_at TIMESTAMPTZ,
    submitted_by TEXT,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    observed_at TIMESTAMPTZ,
    content_sha256 CHAR(64),
    source_file_name TEXT,
    source_content_type TEXT,
    source_gcs_bucket TEXT,
    source_gcs_object_name TEXT,
    source_gcs_generation BIGINT,
    duplicate_of_document_id UUID REFERENCES market_intel.news_documents(document_id),
    content_storage_policy TEXT NOT NULL CHECK (
        content_storage_policy IN (
            'full_text_permitted',
            'excerpt_only',
            'user_authorized_upload'
        )
    ),
    extracted_text TEXT,
    permitted_excerpt TEXT,
    gcs_bucket TEXT,
    gcs_object_name TEXT,
    gcs_generation BIGINT,
    processing_status TEXT NOT NULL CHECK (
        processing_status IN (
            'queued',
            'processing',
            'indexed',
            'review_required',
            'duplicate',
            'failed',
            'deleting',
            'deleted'
        )
    ),
    processing_error_code TEXT,
    processing_error_summary TEXT,
    rag_corpus_resource_name TEXT,
    rag_file_resource_name TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at TIMESTAMPTZ,
    CONSTRAINT news_documents_logical_version_key
        UNIQUE (logical_document_id, version),
    CONSTRAINT news_documents_content_hash_format
        CHECK (content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'),
    CONSTRAINT news_documents_upload_object_pair
        CHECK (
            (gcs_bucket IS NULL AND gcs_object_name IS NULL)
            OR (gcs_bucket IS NOT NULL AND gcs_object_name IS NOT NULL)
        ),
    CONSTRAINT news_documents_source_object_pair
        CHECK (
            (source_gcs_bucket IS NULL AND source_gcs_object_name IS NULL)
            OR (source_gcs_bucket IS NOT NULL AND source_gcs_object_name IS NOT NULL)
        ),
    CONSTRAINT news_documents_text_policy
        CHECK (
            content_storage_policy <> 'excerpt_only'
            OR extracted_text IS NULL
        ),
    CONSTRAINT news_documents_deleted_tombstone
        CHECK (
            deleted_at IS NULL
            OR (
                processing_status = 'deleted'
                AND source_url IS NULL
                AND canonical_url IS NULL
                AND submitted_by IS NULL
                AND publisher IS NULL
                AND title IS NULL
                AND published_at IS NULL
                AND content_sha256 IS NULL
                AND extracted_text IS NULL
                AND permitted_excerpt IS NULL
                AND gcs_bucket IS NULL
                AND gcs_object_name IS NULL
                AND source_file_name IS NULL
                AND source_content_type IS NULL
                AND source_gcs_bucket IS NULL
                AND source_gcs_object_name IS NULL
                AND source_gcs_generation IS NULL
                AND duplicate_of_document_id IS NULL
                AND rag_corpus_resource_name IS NULL
                AND rag_file_resource_name IS NULL
            )
        )
);

CREATE UNIQUE INDEX IF NOT EXISTS news_documents_current_url_key
    ON market_intel.news_documents (canonical_url)
    WHERE is_current AND deleted_at IS NULL AND canonical_url IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS news_documents_current_hash_key
    ON market_intel.news_documents (content_sha256)
    WHERE is_current AND deleted_at IS NULL AND content_sha256 IS NOT NULL;

CREATE INDEX IF NOT EXISTS news_documents_status_submitted_idx
    ON market_intel.news_documents (processing_status, submitted_at DESC)
    WHERE deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS market_intel.submission_events (
    event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES market_intel.news_documents(document_id),
    submitted_by TEXT,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    duplicate_match TEXT CHECK (
        duplicate_match IS NULL
        OR duplicate_match IN ('canonical_url', 'content_sha256')
    ),
    request_id TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS submission_events_document_submitted_idx
    ON market_intel.submission_events (document_id, submitted_at DESC);

CREATE TABLE IF NOT EXISTS market_intel.injury_signals (
    signal_id UUID PRIMARY KEY,
    document_id UUID NOT NULL REFERENCES market_intel.news_documents(document_id),
    document_version INTEGER NOT NULL,
    player_name TEXT NOT NULL CHECK (length(btrim(player_name)) > 0),
    player_key TEXT,
    team_name TEXT,
    team_key TEXT,
    game_id VARCHAR(64) REFERENCES game_tracker.games(game_id),
    game_link_status TEXT NOT NULL CHECK (
        game_link_status IN ('matched', 'unresolved', 'not_stated')
    ),
    affected_game_date DATE,
    status_normalized TEXT NOT NULL CHECK (
        status_normalized IN (
            'out',
            'doubtful',
            'questionable',
            'probable',
            'available',
            'unknown'
        )
    ),
    status_source_text TEXT NOT NULL CHECK (length(btrim(status_source_text)) > 0),
    claim_state TEXT NOT NULL CHECK (
        claim_state IN ('confirmed', 'reported', 'unclear')
    ),
    confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    confidence_rationale TEXT NOT NULL CHECK (length(btrim(confidence_rationale)) > 0),
    evidence_quote TEXT NOT NULL CHECK (length(btrim(evidence_quote)) > 0),
    evidence_chunk_id TEXT,
    report_published_at TIMESTAMPTZ,
    observed_at TIMESTAMPTZ NOT NULL,
    extraction_version TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (
        review_status IN ('pending', 'approved', 'rejected')
    ),
    reviewed_by TEXT,
    reviewed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT injury_signals_match_has_game
        CHECK (game_link_status <> 'matched' OR game_id IS NOT NULL),
    CONSTRAINT injury_signals_nonmatch_has_no_game
        CHECK (game_link_status = 'matched' OR game_id IS NULL),
    CONSTRAINT injury_signals_review_fields
        CHECK (
            (review_status = 'pending' AND reviewed_by IS NULL AND reviewed_at IS NULL)
            OR (
                review_status IN ('approved', 'rejected')
                AND reviewed_by IS NOT NULL
                AND reviewed_at IS NOT NULL
            )
        ),
    CONSTRAINT injury_signals_idempotency_key
        UNIQUE (document_id, document_version, extraction_version, signal_id)
);

CREATE INDEX IF NOT EXISTS injury_signals_team_observed_idx
    ON market_intel.injury_signals (team_key, observed_at DESC);

CREATE INDEX IF NOT EXISTS injury_signals_player_observed_idx
    ON market_intel.injury_signals (player_key, observed_at DESC);

CREATE INDEX IF NOT EXISTS injury_signals_game_observed_idx
    ON market_intel.injury_signals (game_id, observed_at DESC);

CREATE INDEX IF NOT EXISTS injury_signals_status_observed_idx
    ON market_intel.injury_signals (status_normalized, observed_at DESC);

CREATE INDEX IF NOT EXISTS injury_signals_review_observed_idx
    ON market_intel.injury_signals (review_status, observed_at DESC);

CREATE TABLE IF NOT EXISTS market_intel.signal_review_events (
    review_event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    signal_id UUID NOT NULL REFERENCES market_intel.injury_signals(signal_id),
    actor_subject TEXT NOT NULL,
    previous_status TEXT NOT NULL CHECK (
        previous_status IN ('pending', 'approved', 'rejected')
    ),
    new_status TEXT NOT NULL CHECK (
        new_status IN ('pending', 'approved', 'rejected')
    ),
    request_id TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS signal_review_events_signal_created_idx
    ON market_intel.signal_review_events (signal_id, created_at DESC);

CREATE TABLE IF NOT EXISTS market_intel.processing_attempts (
    attempt_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES market_intel.news_documents(document_id),
    task_name TEXT,
    request_id TEXT NOT NULL,
    attempt_number INTEGER NOT NULL CHECK (attempt_number > 0),
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    outcome TEXT NOT NULL CHECK (
        outcome IN ('running', 'succeeded', 'retryable_failure', 'terminal_failure')
    ),
    safe_error_code TEXT,
    UNIQUE (document_id, attempt_number)
);

CREATE INDEX IF NOT EXISTS processing_attempts_document_started_idx
    ON market_intel.processing_attempts (document_id, started_at DESC);

CREATE TABLE IF NOT EXISTS market_intel.source_evaluations (
    evaluation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_name TEXT NOT NULL CHECK (length(btrim(provider_name)) > 0),
    documentation_urls JSONB NOT NULL CHECK (jsonb_typeof(documentation_urls) = 'array'),
    submitted_by TEXT NOT NULL,
    submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    rubric_version TEXT NOT NULL,
    category_ratings JSONB NOT NULL CHECK (jsonb_typeof(category_ratings) = 'object'),
    evidence_citations JSONB NOT NULL CHECK (jsonb_typeof(evidence_citations) = 'array'),
    unknowns JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(unknowns) = 'array'),
    recommendation TEXT NOT NULL CHECK (
        recommendation IN ('investigate', 'pilot', 'reject')
    ),
    confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
    human_decision TEXT CHECK (
        human_decision IS NULL
        OR human_decision IN ('investigate', 'pilot', 'reject', 'defer')
    ),
    human_decision_by TEXT,
    human_decision_at TIMESTAMPTZ,
    human_decision_rationale TEXT
);

CREATE INDEX IF NOT EXISTS source_evaluations_submitted_idx
    ON market_intel.source_evaluations (submitted_at DESC);

CREATE TABLE IF NOT EXISTS market_intel.deletion_audit (
    deletion_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL,
    request_id TEXT NOT NULL,
    actor_subject TEXT NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    outcome TEXT NOT NULL CHECK (
        outcome IN ('requested', 'completed', 'failed')
    ),
    safe_error_code TEXT
);

COMMIT;
