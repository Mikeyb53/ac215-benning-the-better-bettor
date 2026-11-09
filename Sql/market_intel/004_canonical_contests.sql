-- Manual migration after 003. No source rows or immutable artifacts are rewritten.
BEGIN;

CREATE VIEW market_intel.canonical_contests AS
WITH grouped AS (
SELECT min(game_id)::varchar(64) AS game_id,
       md5(jsonb_build_array(sport_key, home_team, away_team,
           (commence_time AT TIME ZONE 'UTC')::date)::text) AS canonical_contest_id,
       sport_key, home_team, away_team,
       (commence_time AT TIME ZONE 'UTC')::date AS contest_date,
       min(commence_time) AS source_commence_time,
       array_agg(game_id ORDER BY game_id) AS source_game_ids,
       jsonb_agg(jsonb_build_object('game_id', game_id, 'scheduled_kickoff', commence_time)
                 ORDER BY game_id) AS source_provenance,
       CASE WHEN sport_key IS NULL OR min(commence_time) IS NULL
                  OR btrim(home_team) = '' OR btrim(away_team) = ''
                  OR home_team = away_team THEN 'ambiguous_identity'
            WHEN count(*) > 1 AND sport_key <> 'americanfootball_ncaaf'
                 THEN 'ambiguous_identity'
            WHEN max(commence_time) - min(commence_time) > INTERVAL '1 hour'
                 THEN 'ambiguous_schedule'
            WHEN count(*) = 1 THEN 'exact'
            ELSE 'reconciled' END AS mapping_status
FROM game_tracker.games
GROUP BY sport_key, home_team, away_team, (commence_time AT TIME ZONE 'UTC')::date
)
SELECT game_id, canonical_contest_id, sport_key, home_team, away_team, contest_date,
       least(source_commence_time, (
           SELECT min(p.scheduled_kickoff)
           FROM market_intel.game_replay_projections p
           WHERE p.game_id = ANY(grouped.source_game_ids)
       )) AS commence_time,
       source_game_ids, source_provenance, mapping_status
FROM grouped;

CREATE VIEW market_intel.contest_source_mapping AS
SELECT c.*, g.game_id AS source_game_id, g.commence_time AS source_scheduled_kickoff
FROM market_intel.canonical_contests c
JOIN game_tracker.games g ON g.game_id = ANY(c.source_game_ids);

-- All quote snapshots, never DISTINCT/latest here. Eligibility uses exact instants.
CREATE VIEW market_intel.gameday_quote_history AS
SELECT c.*, m.snapshot_id, m.bookmaker_key, m.snapshot_timestamp,
       m.home_spread, m.home_spread_price, m.away_spread, m.away_spread_price,
       m.home_h2h_price, m.away_h2h_price,
       c.source_scheduled_kickoff AS quote_source_kickoff
FROM market_intel.contest_source_mapping c
JOIN game_tracker.market_snapshots m ON m.game_id = c.source_game_id;

CREATE FUNCTION market_intel.contest_scores_at(cutoff TIMESTAMPTZ)
RETURNS TABLE (
    game_id VARCHAR(64), commence_time TIMESTAMPTZ, sport_key VARCHAR(50),
    home_team VARCHAR(100), away_team VARCHAR(100), home_score INTEGER, away_score INTEGER,
    completed BOOLEAN, last_update TIMESTAMPTZ, source_score_game_id VARCHAR(64),
    score_source_kickoff TIMESTAMPTZ, score_status TEXT, canonical_contest_id TEXT,
    source_game_ids VARCHAR(64)[], source_provenance JSONB, mapping_status TEXT
) LANGUAGE sql STABLE AS $$
    SELECT c.game_id, c.commence_time, c.sport_key, c.home_team, c.away_team,
           CASE WHEN conflicts.n = 1 AND c.mapping_status IN ('exact','reconciled') THEN s.home_score END,
           CASE WHEN conflicts.n = 1 AND c.mapping_status IN ('exact','reconciled') THEN s.away_score END,
           conflicts.n = 1 AND c.mapping_status IN ('exact','reconciled'),
           s.last_update, s.game_id, sg.commence_time,
           CASE WHEN c.mapping_status NOT IN ('exact','reconciled') THEN c.mapping_status
                WHEN conflicts.n > 1 THEN 'ambiguous_score'
                WHEN conflicts.n = 1 THEN 'completed'
                ELSE 'no_eligible_score' END,
           c.canonical_contest_id, c.source_game_ids, c.source_provenance, c.mapping_status
    FROM market_intel.canonical_contests c
    LEFT JOIN LATERAL (
        SELECT count(DISTINCT (sc.home_score, sc.away_score)) AS n
        FROM game_tracker.scores sc
        WHERE sc.game_id = ANY(c.source_game_ids) AND sc.completed IS TRUE
          AND sc.home_score >= 0 AND sc.away_score >= 0
          AND sc.last_update <= cutoff AND c.commence_time <= cutoff
    ) conflicts ON TRUE
    LEFT JOIN LATERAL (
        SELECT sc.* FROM game_tracker.scores sc
        WHERE sc.game_id = ANY(c.source_game_ids) AND sc.completed IS TRUE
          AND sc.home_score >= 0 AND sc.away_score >= 0
          AND sc.last_update <= cutoff AND c.commence_time <= cutoff
        ORDER BY sc.last_update DESC, sc.game_id LIMIT 1
    ) s ON TRUE
    LEFT JOIN game_tracker.games sg ON sg.game_id = s.game_id;
$$;

-- Preserve the reviewed/deleted/cutoff injury policy from migration 002.
ALTER VIEW market_intel.gameday_intel RENAME TO gameday_source_intel;
CREATE VIEW market_intel.gameday_intel AS
SELECT c.game_id, c.commence_time AT TIME ZONE 'UTC' AS kickoff_utc,
       c.sport_key AS sport, c.home_team, c.away_team,
       s.home_score, s.away_score, s.completed,
       i.home_injuries, i.away_injuries,
       c.canonical_contest_id, c.source_game_ids, c.source_provenance, c.mapping_status,
       s.source_score_game_id, s.score_source_kickoff, s.score_status
FROM market_intel.canonical_contests c
JOIN market_intel.gameday_source_intel i ON i.game_id = c.game_id
JOIN market_intel.contest_scores_at(statement_timestamp()) s ON s.game_id = c.game_id;

CREATE OR REPLACE VIEW market_intel.gameday_market_quotes AS
SELECT DISTINCT ON (game_id, bookmaker_key)
       game_id, commence_time AT TIME ZONE 'UTC' AS kickoff_utc,
       sport_key AS sport, home_team, away_team, snapshot_id, bookmaker_key,
       snapshot_timestamp, home_spread, home_spread_price, away_spread, away_spread_price,
       home_h2h_price, away_h2h_price,
       canonical_contest_id, source_game_id, quote_source_kickoff, mapping_status
FROM market_intel.gameday_quote_history
WHERE bookmaker_key IS NOT NULL AND snapshot_timestamp <= statement_timestamp()
  AND snapshot_timestamp < commence_time AND mapping_status IN ('exact','reconciled')
ORDER BY game_id, bookmaker_key, snapshot_timestamp DESC, snapshot_id DESC;

CREATE FUNCTION market_intel.contest_injuries_at(
    team_name TEXT, kickoff TIMESTAMPTZ, cutoff TIMESTAMPTZ
) RETURNS JSON LANGUAGE sql STABLE AS $$
    SELECT coalesce(jsonb_agg(jsonb_build_object(
        'player', i.player_name, 'player_status', i.status_normalized,
        'report_date', i.observed_at, 'signal_id', i.signal_id,
        'claim_state', i.claim_state, 'source_title', d.title,
        'source_url', coalesce(d.canonical_url, d.source_url)
    ) ORDER BY i.observed_at DESC, i.signal_id), '[]'::jsonb)::json
    FROM market_intel.injury_signals i
    JOIN market_intel.news_documents d
      ON d.document_id = i.document_id AND d.version = i.document_version
    WHERE EXISTS (
        SELECT 1 FROM market_intel.team_name_lookup a
        JOIN market_intel.game_team_embeddings e ON e.team_id = a.game_team_id
        WHERE a.signal_team_name = btrim(i.team_name)
          AND a.review_status = 'auto_accepted' AND a.candidate_rank = 1
          AND a.refreshed_at <= cutoff AND e.team_name = $1
    )
      AND i.review_status = 'approved' AND i.reviewed_at <= cutoff
      AND i.observed_at <= cutoff
      AND (i.report_published_at IS NULL OR i.report_published_at <= cutoff)
      AND (
          i.affected_game_date = (kickoff AT TIME ZONE 'UTC')::date
          OR (i.affected_game_date IS NULL
              AND i.observed_at >= cutoff - INTERVAL '7 days')
      )
      AND d.is_current IS TRUE AND d.deleted_at IS NULL
      AND d.processing_status NOT IN ('deleted', 'deleting');
$$;

-- Preserve the legacy flattened historical surface, without multiplying injuries.
CREATE OR REPLACE VIEW market_intel.gameday_intel_l3d AS
SELECT g.home_team, g.away_team, c.contest_date AS commence_date,
       g.home_score, g.away_score, g.completed,
       q.snapshot_id, q.bookmaker_key, q.snapshot_timestamp,
       q.home_spread, q.home_spread_price, q.away_spread, q.away_spread_price,
       q.home_h2h_price, q.away_h2h_price,
       market_intel.contest_injuries_at(
           g.home_team, c.commence_time,
           coalesce(q.snapshot_timestamp, statement_timestamp())
       ) AS home_injury_sum,
       market_intel.contest_injuries_at(
           g.away_team, c.commence_time,
           coalesce(q.snapshot_timestamp, statement_timestamp())
       ) AS away_injury_sum,
       g.game_id, g.canonical_contest_id, q.source_game_id,
       q.quote_source_kickoff, g.source_score_game_id, g.score_source_kickoff,
       g.mapping_status, g.score_status
FROM market_intel.gameday_intel g
JOIN market_intel.canonical_contests c USING (game_id)
LEFT JOIN market_intel.gameday_quote_history q
  ON q.game_id = g.game_id
 AND q.bookmaker_key IS NOT NULL
 AND q.snapshot_timestamp <= statement_timestamp()
 AND q.snapshot_timestamp < c.commence_time;

ALTER TABLE market_intel.game_replay_ledger
    ADD COLUMN canonical_contest_id TEXT,
    ADD COLUMN source_game_id VARCHAR(64),
    ADD COLUMN quote_source_kickoff TIMESTAMPTZ,
    ADD COLUMN source_score_game_id VARCHAR(64),
    ADD COLUMN score_source_kickoff TIMESTAMPTZ,
    ADD COLUMN source_provenance JSONB,
    ADD COLUMN mapping_status TEXT,
    ADD COLUMN score_status TEXT;

CREATE VIEW market_intel.contest_replay_projections AS
SELECT p.*, c.game_id AS canonical_game_id, c.canonical_contest_id,
       c.commence_time AS conservative_kickoff, c.mapping_status
FROM market_intel.game_replay_projections p
JOIN market_intel.contest_source_mapping c ON c.source_game_id = p.game_id;

CREATE VIEW market_intel.contest_capture_failures AS
SELECT f.*, c.game_id AS canonical_game_id
FROM market_intel.game_replay_capture_failures f
JOIN market_intel.contest_source_mapping c ON c.source_game_id = f.game_id;

COMMIT;
