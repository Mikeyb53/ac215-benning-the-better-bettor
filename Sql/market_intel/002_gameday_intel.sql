-- Read-only point-in-time projection for the authenticated Gameday workspace.
-- Safe to apply after 001_initial_schema.sql and ncaa_entity_embedding.sql.
-- Does not execute embedding/model calls, apply data migrations, or grant access.
BEGIN;

DROP VIEW IF EXISTS market_intel.gameday_intel;

CREATE VIEW market_intel.gameday_intel AS
SELECT g.game_id,
       g.commence_time AT TIME ZONE 'UTC' AS kickoff_utc,
       g.sport_key AS sport,
       g.home_team,
       g.away_team,
       s.home_score,
       s.away_score,
       s.completed,
       home_signals.injuries AS home_injuries,
       away_signals.injuries AS away_injuries
FROM game_tracker.games AS g
LEFT JOIN game_tracker.scores AS s
  ON s.game_id = g.game_id
 AND s.completed IS TRUE
 AND s.last_update <= statement_timestamp()
 AND g.commence_time <= statement_timestamp()
LEFT JOIN LATERAL (
    SELECT COALESCE(
        jsonb_agg(jsonb_build_object(
            'signal_id', i.signal_id,
            'player', i.player_name,
            'status', i.status_normalized,
            'claim_state', i.claim_state,
            'observed_at', i.observed_at,
            'affected_game_date', i.affected_game_date,
            'evidence_quote', i.evidence_quote,
            'source_title', d.title,
            'source_url', COALESCE(d.canonical_url, d.source_url)
        ) ORDER BY i.observed_at DESC, i.signal_id),
        '[]'::jsonb
    ) AS injuries
    FROM market_intel.injury_signals AS i
    JOIN market_intel.news_documents AS d
      ON d.document_id = i.document_id AND d.version = i.document_version
    JOIN market_intel.team_name_lookup AS a
      ON a.signal_team_name = btrim(i.team_name)
     AND a.review_status = 'auto_accepted'
     AND a.candidate_rank = 1
      AND a.refreshed_at <= statement_timestamp()
    JOIN market_intel.game_team_embeddings AS mapped_team
      ON mapped_team.team_id = a.game_team_id
    WHERE mapped_team.team_name = g.home_team
      AND i.review_status = 'approved'
      AND i.observed_at <= statement_timestamp()
      AND i.reviewed_at <= statement_timestamp()
      AND (i.report_published_at IS NULL OR i.report_published_at <= statement_timestamp())
      AND (
          i.affected_game_date = (g.commence_time AT TIME ZONE 'UTC')::date
          OR (
              i.affected_game_date IS NULL
              AND i.observed_at >= statement_timestamp() - INTERVAL '7 days'
          )
      )
      AND d.is_current IS TRUE
      AND d.deleted_at IS NULL
      AND d.processing_status NOT IN ('deleted', 'deleting')
) AS home_signals ON TRUE
LEFT JOIN LATERAL (
    SELECT COALESCE(
        jsonb_agg(jsonb_build_object(
            'signal_id', i.signal_id,
            'player', i.player_name,
            'status', i.status_normalized,
            'claim_state', i.claim_state,
            'observed_at', i.observed_at,
            'affected_game_date', i.affected_game_date,
            'evidence_quote', i.evidence_quote,
            'source_title', d.title,
            'source_url', COALESCE(d.canonical_url, d.source_url)
        ) ORDER BY i.observed_at DESC, i.signal_id),
        '[]'::jsonb
    ) AS injuries
    FROM market_intel.injury_signals AS i
    JOIN market_intel.news_documents AS d
      ON d.document_id = i.document_id AND d.version = i.document_version
    JOIN market_intel.team_name_lookup AS a
      ON a.signal_team_name = btrim(i.team_name)
     AND a.review_status = 'auto_accepted'
     AND a.candidate_rank = 1
      AND a.refreshed_at <= statement_timestamp()
    JOIN market_intel.game_team_embeddings AS mapped_team
      ON mapped_team.team_id = a.game_team_id
    WHERE mapped_team.team_name = g.away_team
      AND i.review_status = 'approved'
      AND i.observed_at <= statement_timestamp()
      AND i.reviewed_at <= statement_timestamp()
      AND (i.report_published_at IS NULL OR i.report_published_at <= statement_timestamp())
      AND (
          i.affected_game_date = (g.commence_time AT TIME ZONE 'UTC')::date
          OR (
              i.affected_game_date IS NULL
              AND i.observed_at >= statement_timestamp() - INTERVAL '7 days'
          )
      )
      AND d.is_current IS TRUE
      AND d.deleted_at IS NULL
      AND d.processing_status NOT IN ('deleted', 'deleting')
) AS away_signals ON TRUE;

COMMENT ON VIEW market_intel.gameday_intel IS
    'Point-in-time game labels and injury context; market snapshots are exposed by gameday_market_quotes. '
    'Only approved signals with accepted aliases are included; undated signals are bounded to 7 days.';

DROP VIEW IF EXISTS market_intel.gameday_market_quotes;

CREATE VIEW market_intel.gameday_market_quotes AS
WITH eligible_snapshots AS (
    SELECT DISTINCT ON (m.game_id, m.bookmaker_key)
           m.game_id, m.snapshot_id, m.bookmaker_key, m.snapshot_timestamp,
           m.home_spread, m.home_spread_price, m.away_spread,
           m.away_spread_price, m.home_h2h_price, m.away_h2h_price
    FROM game_tracker.market_snapshots AS m
    WHERE m.bookmaker_key IS NOT NULL
      AND m.snapshot_timestamp <= statement_timestamp()
    ORDER BY m.game_id, m.bookmaker_key, m.snapshot_timestamp DESC, m.snapshot_id DESC
)
SELECT g.game_id,
       g.commence_time AT TIME ZONE 'UTC' AS kickoff_utc,
       g.sport_key AS sport,
       g.home_team,
       g.away_team,
       odds.snapshot_id,
       odds.bookmaker_key,
       odds.snapshot_timestamp,
       odds.home_spread,
       odds.home_spread_price,
       odds.away_spread,
       odds.away_spread_price,
       odds.home_h2h_price,
       odds.away_h2h_price
FROM eligible_snapshots AS odds
JOIN game_tracker.games AS g USING (game_id);

COMMENT ON VIEW market_intel.gameday_market_quotes IS
    'Latest per-book odds snapshots observed by statement time; separate from score labels.';

COMMIT;
