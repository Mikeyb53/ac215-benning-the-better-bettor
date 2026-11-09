-- Apply manually after 004. Completion/update date never determines contest identity.
-- Source kickoff revisions may cross midnight; six hours bounds automatic matching.
BEGIN;

CREATE OR REPLACE VIEW market_intel.canonical_contests AS
WITH ordered AS (
    SELECT g.*,
           lag(commence_time) OVER (
               PARTITION BY sport_key, home_team, away_team
               ORDER BY commence_time NULLS LAST, game_id
           ) AS previous_kickoff
    FROM game_tracker.games g
), boundaries AS (
    SELECT *,
           CASE WHEN previous_kickoff IS NULL OR commence_time IS NULL
                     OR commence_time - previous_kickoff > INTERVAL '6 hours'
                THEN 1 ELSE 0 END AS starts_contest
    FROM ordered
), clustered AS (
    SELECT *,
           sum(starts_contest) OVER (
               PARTITION BY sport_key, home_team, away_team
               ORDER BY commence_time NULLS LAST, game_id
               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
           ) AS contest_group
    FROM boundaries
), grouped AS (
    SELECT min(game_id)::varchar(64) AS game_id,
           md5(jsonb_build_array(
               sport_key, home_team, away_team,
               to_char(min(commence_time) AT TIME ZONE 'UTC',
                       'YYYY-MM-DD"T"HH24:MI:SS.US')
           )::text) AS canonical_contest_id,
           sport_key, home_team, away_team,
           (min(commence_time) AT TIME ZONE 'UTC')::date AS contest_date,
           min(commence_time) AS source_commence_time,
           array_agg(game_id ORDER BY game_id) AS source_game_ids,
           jsonb_agg(jsonb_build_object(
               'game_id', game_id, 'scheduled_kickoff', commence_time
           ) ORDER BY game_id) AS source_provenance,
           CASE WHEN sport_key IS NULL OR min(commence_time) IS NULL
                          OR btrim(home_team) = '' OR btrim(away_team) = ''
                          OR home_team = away_team THEN 'ambiguous_identity'
                WHEN count(*) > 1 AND sport_key <> 'americanfootball_ncaaf'
                     THEN 'ambiguous_identity'
                -- A chain of nearby revisions must not merge a multi-day series.
                WHEN max(commence_time) - min(commence_time) > INTERVAL '6 hours'
                     THEN 'ambiguous_schedule'
                WHEN count(*) = 1 THEN 'exact'
                ELSE 'reconciled' END AS mapping_status
    FROM clustered
    GROUP BY sport_key, home_team, away_team, contest_group
)
SELECT game_id, canonical_contest_id, sport_key, home_team, away_team, contest_date,
       least(source_commence_time, (
           SELECT min(p.scheduled_kickoff)
           FROM market_intel.game_replay_projections p
           WHERE p.game_id = ANY(grouped.source_game_ids)
       )) AS commence_time,
       source_game_ids, source_provenance, mapping_status
FROM grouped;

COMMENT ON VIEW market_intel.canonical_contests IS
    'Exact sport and oriented teams; kickoff clusters across dates bounded to six hours. '
    'Long chained clusters are ambiguous; completion/update dates never split contests. '
    'Earliest source/captured kickoff remains the conservative pregame boundary.';

COMMIT;
