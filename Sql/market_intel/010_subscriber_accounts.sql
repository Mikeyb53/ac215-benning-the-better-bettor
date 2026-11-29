-- Apply manually after 009. Subscriber access is independent of the staff allowlist.
BEGIN;

CREATE TABLE market_intel.subscriber_invitations (
    email TEXT PRIMARY KEY CHECK (email = lower(btrim(email)) AND email <> ''),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    approved_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE market_intel.subscriber_accounts (
    subscriber_id UUID PRIMARY KEY,
    google_subject TEXT NOT NULL UNIQUE CHECK (google_subject <> ''),
    invitation_email TEXT NOT NULL UNIQUE
        REFERENCES market_intel.subscriber_invitations(email),
    paper_only_acknowledged_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

COMMIT;
