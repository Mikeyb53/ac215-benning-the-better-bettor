# Market Intelligence Service

An independent Python service for the NCAAF injury/availability MVP. It does
not run or modify commands in `odds-pipeline`.

## Implemented MVP

- The Google Identity sign-in dashboard is allowlist-gated; all analyst APIs
  require a verified Google ID token.
- Analysts submit public HTTPS URLs or explicitly authorized PDF/plain-text
  reports. The API bounds uploads and queues report processing in Cloud Tasks.
- An authenticated worker safely fetches the public page, asks Gemini on
  Vertex AI for evidence-grounded injury signals, stores permitted text, and
  imports it into a Vertex AI RAG Engine corpus backed by `RagManagedDb`.
- Analysts can filter/review signals, inspect report revisions, ask
  evidence-bounded questions with exact-quote citations, and submit public
  provider documentation for a source scorecard and human decision.
- Conflicting active reports are flagged on signals; low-confidence or
  unresolved pending signals are shown when analysts explicitly filter to
  pending review.
- Correcting a processed URL report creates a new version; the old version
  remains active until replacement processing succeeds, then its RAG file is
  removed. Analysts can retry eligible failures and request report deletion.
- Unit tests use fakes for Google Cloud; no real cloud/model call or deployment
  is part of the test suite.

### API routes

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness check |
| `GET` | `/` | Analyst dashboard |
| `GET` | `/api/v1/config` | Public OAuth client ID for dashboard sign-in |
| `POST` | `/api/v1/reports/urls` | Submit a URL with `full_text_permitted` or `excerpt_only` policy |
| `POST` | `/api/v1/reports/uploads?filename=...&authorized=true` | Upload authorized PDF/TXT/Markdown as a raw request body |
| `POST` | `/api/v1/reports/feeds` | Submit an RSS/Atom feed URL (`{"feed_url", "authorized": true}`); up to 25 items become reports, using `content:encoded` (or `description`), deduplicated by content hash. Sites may block Cloud Run egress, and you are responsible for the feed's terms of use |
| `GET` | `/api/v1/reports` | Paginated report list, optionally filtered by processing status |
| `GET` | `/api/v1/reports/{document_id}` | Read processing status and safe error metadata |
| `GET` | `/api/v1/reports/{document_id}/detail` | Read report metadata and extracted signals |
| `POST` | `/api/v1/reports/{document_id}/corrections` | Queue a replacement public URL as a new revision |
| `POST` | `/api/v1/reports/{document_id}/retry` | Retry an eligible failed URL or upload |
| `DELETE` | `/api/v1/reports/{document_id}` | Remove report content and retain a minimal deletion audit |
| `GET` | `/api/v1/signals` | Filter injury signals by player, team, game/date, status, and review state |
| `POST` | `/api/v1/signals/{signal_id}/review` | Approve, reject, or reset an injury-signal review |
| `POST` | `/api/v1/questions` | Answer a report question with verified evidence citations |
| `POST` | `/api/v1/source-evaluations` | Evaluate up to five public provider-documentation URLs |
| `GET` | `/api/v1/source-evaluations` | Paginated source evaluation history |
| `GET` | `/api/v1/source-evaluations/{evaluation_id}` | Read an evidence scorecard and decision |
| `POST` | `/api/v1/source-evaluations/{evaluation_id}/decision` | Record a human decision and rationale |
| `POST` | `/tasks/process` | Cloud Tasks-only worker endpoint |

The source evaluator fetches only submitted public HTML/plain-text
documentation, scores NCAAF coverage, historical depth, update frequency, data
quality, documented price, licensing clarity, and integration effort, and
retains only exact-quote-verified citations. It does not contact provider APIs
or alter the odds pipeline. Q&A returns insufficient evidence if it cannot
resolve a retrieved RAG source to an active database record or validate an
exact supporting quote.

Uploads require the caller's explicit authorization attestation. Defaults are
10 MiB maximum body, 50 PDF pages, and 1200 excerpt characters; PDF and UTF-8
TXT/Markdown are supported. A corrected URL is indexed as the new current
revision only after successful processing; upload revisions are not yet
supported.

## Local development

From this directory:

```sh
uv sync --extra test
uv run pytest
uv run uvicorn market_intelligence.main:app --reload
```

The API requires runtime configuration even when used locally. To run against
cloud services, use Application Default Credentials or the attached Cloud Run
service identity; do not package or check in a service-account JSON key.

## Container image

Build from this directory so the Dockerfile can use the locked dependencies:

```sh
docker build -t market-intelligence:local .
```

The same image backs the single Cloud Run service (dashboard, API and worker).
Set runtime configuration in Cloud Run and attach the dedicated runtime
service identity; do not bake credentials or `.env` files into the image.

## Deploy to Cloud Run

```sh
market-intelligence/scripts/deploy.sh                 # IAM-only (use the proxy)
ALLOW_UNAUTHENTICATED=true market-intelligence/scripts/deploy.sh
```

The script builds with Cloud Build, deploys the single service (API, dashboard
and worker) with the runtime service account and Cloud SQL attachment, and sets
`TASK_TARGET_URL`/`TASK_OIDC_AUDIENCE` from the deterministic URL
`https://market-intel-<project-number>.us-east1.run.app`. All defaults are
overridable via environment variables. Each service URL (and
`http://localhost:8080` for the proxy) must be an authorized JavaScript origin
on the OAuth client.

## Runtime configuration

| Environment variable | Purpose |
| --- | --- |
| `GOOGLE_CLOUD_PROJECT` | Google Cloud project |
| `GOOGLE_CLOUD_REGION` | Vertex AI region |
| `GEMINI_MODEL` | Approved Gemini model name |
| `RAG_CORPUS_RESOURCE_NAME` | RAG corpus resource, e.g. `projects/<project-number>/locations/us-west1/ragCorpora/<id>`; the RAG project and location are derived from it (`GOOGLE_CLOUD_REGION` remains the Gemini region) |
| `CONTENT_BUCKET` | Cloud Storage bucket for staged RAG text |
| `TEAM_ALLOWLIST` | Comma-separated Google account emails |
| `OAUTH_CLIENT_ID` | Expected user ID-token audience |
| `CLOUD_SQL_INSTANCE` | Cloud SQL instance connection name (or use `DATABASE_URL`) |
| `DATABASE_NAME` | PostgreSQL database name |
| `DATABASE_USER` | Cloud SQL IAM database user; for the dedicated runtime service account use `market-intel-runtime-648@ac215-l3d-labs.iam` (without `.gserviceaccount.com`) |
| `DATABASE_URL` | Optional direct PostgreSQL URL for local development |
| `GAMEDAY_DATABASE_USER` | Optional separate Cloud SQL IAM identity for read-only Gameday queries |
| `GAMEDAY_DATABASE_URL` | Optional direct read-only PostgreSQL URL for Gameday |
| `TASKS_LOCATION` | Cloud Tasks queue location |
| `TASKS_QUEUE` | Cloud Tasks queue name |
| `TASK_TARGET_URL` | Full Cloud Run worker URL |
| `TASK_OIDC_AUDIENCE` | OIDC audience configured for Cloud Tasks delivery |
| `TASK_SERVICE_ACCOUNT` | Service identity used by Cloud Tasks OIDC |
| `MAX_UPLOAD_BYTES` | Upload body limit (default: 10485760) |
| `MAX_PDF_PAGES` | PDF page limit (default: 50) |
| `EXCERPT_MAX_CHARS` | Maximum stored/indexed excerpt size (default: 1200) |

For Cloud SQL IAM verification from a developer environment, the
`iamcredentials.googleapis.com` API must be enabled and the developer identity
used for verification must be allowed to impersonate the runtime service
account. Production Cloud Run should attach
`market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com` directly;
do not deploy a service-account key.

The initial
[`../Sql/market_intel/001_initial_schema.sql`](../Sql/market_intel/001_initial_schema.sql)
migration has been applied to the existing `bettor_db` database after
confirming `game_tracker.games` was present. The runtime does not apply
migrations automatically. Cloud resource provisioning, runtime IAM, quotas,
and real model/RAG calls have not been provisioned or tested by the unit suite.

## Gameday matchup intelligence

The **Gameday** tab is part of this authenticated market-intelligence dashboard.
It lists upcoming NCAAF games and loads one selected game's recent records,
last-five net points, opponent historical margin, an opponent-adjusted
ridge-regularized team score/margin forecast, bookmaker quotes, approved injury
citations, and hypothetical cross-book arbitrage allocations. It is advisory
only; no orders or wagers are sent. Quotes are the latest per bookmaker with
snapshot timestamps and freshness warnings; a stored observation is not an
execution guarantee. Arbitrage requires valid nonzero American odds, opposite
outcomes at distinct bookmakers, and for spreads exactly equal-and-opposite
lines. Both books' settlement rules must agree. Spreads can push and are
explicitly caveated. Budget
must be finite and between $0.01 and $100,000. Quote observations no older
than fifteen minutes at request time are labeled fresh; older/unknown timestamps are
stale or unknown and candidates remain non-executable either way.

Authenticated API routes:

* `GET /api/v1/gameday/games?limit=50`
* `GET /api/v1/gameday/games/{game_id}?budget=100`

Both use the same verified Google identity and allowlist, are `no-store`, and
return a generic 503 on repository/schema failures. The injectable repository
uses a single read-only, repeatable-read transaction for each selected game's
data, parameterized queries, bounded historical result size, and an eight
second statement timeout. Scores, odds snapshots, and injury citations are
queried separately: only completed nonnegative scores updated by the exact
as-of cutoff and games kicked off before that cutoff can enter history. The
model evaluation groups by UTC kickoff date, fits on the earliest 70% of date
groups, uses the next 15% for uncertainty calibration, and reports performance
on the final 15% test period. Missing/incomplete/non-finite/negative scores
are excluded. Forecasts are marked `insufficient_data` unless there are
enough training games, team appearances, calibration examples, and test
examples. Metrics include margin and score/total MAE/RMSE; calibration
coverage is measured on the later test period. No win probability is claimed.
Intervals are empirical diagnostics, not guaranteed calibrated coverage.
Evaluation uses currently stored score revisions; the scores table does not
retain historical label vintages, so this is not a full point-in-time replay.
Future work could compare rating-based and boosted-tree models with the same
strict chronological protocol; the current UI does not claim their results.

## Gamehut

Gamehut is the dashboard/product name. Existing `/api/v1/gamereplay` routes,
`game_replay_*` database objects, code identifiers, and the
`market-intel-game-replay` Scheduler job retain their technical names for
compatibility. This branding change requires no migration or Scheduler changes.

Gamehut (formerly Game Replay) captures the full-precision Ridge forecast as an append-only
projection before kickoff. The capture records the actual database-generated
time separately from the source-data cutoff, scheduled kickoff, model version
and configuration hash, and a hash plus reproducible score-only training
snapshot (game IDs, dates, teams, scores, and score update times). It never
copies injury/news content. Captures distinguish `succeeded`,
`insufficient_data`, and `failed`; failures can be retried, while a successful
capture is never replaced. Inserts check the current kickoff using the
database clock and a database constraint, so a delayed job cannot backdate a
forecast. A projection tied to an odds ingestion is not eligible for that
quote if it was generated afterward.

The authenticated API and dashboard provide:

* `GET /api/v1/gamereplay/games` — paged past-contest list, including missing or
  ambiguous actuals with explicit status, filterable by
  UTC date, team, bookmaker, and moneyline/spread availability.
* `GET /api/v1/gamereplay/games/{game_id}` — immutable capture history,
  including insufficient and failed attempts.
* `POST /api/v1/gamereplay/runs` — creates an asynchronous, bounded run and
  returns its visible `queued` status. Optional filters: `start_date`,
  `end_date`, `team`, `bookmaker`, and `market`.
  Optional `game_id` restricts the run to exactly one resolved contest, accepting
  either the representative ID or any source alias. Unknown IDs return 404;
  other supplied filters intersect with the game restriction. In the dashboard,
  select a game and click **Queue Gamehut: [matchup]** in its capture details.
  This action uses that game's ID and the selected bookmaker/market filters,
  ignoring broad date/team filters. The existing queue action still runs the
  full filtered selection. Both actions create asynchronous runs with the same
  immutable ledger and pre-kickoff safeguards; no schema migration is required
  for the optional setting.
* `GET /api/v1/gamereplay/runs` and `GET /api/v1/gamereplay/runs/{run_id}` —
  run status, reproducibility settings, ledger, denominators, comparisons,
  settlement summaries, and market-only no-vig probability scores.
  Run detail accepts `limit` and `offset` for ledger paging.
* `GET /api/v1/gamereplay/runs/{run_id}/training-snapshots/{training_snapshot_id}` —
  reads a score-only reconstruction snapshot by the immutable reference on
  each reconstructed ledger row. Snapshots are stored once per run/data hash,
  rather than duplicated for every market/bookmaker row.
* `POST /api/v1/gamereplay/runs/{run_id}/retry` — safely requeues a failed run
  from its committed snapshot cursor; per-batch unique keys prevent duplicates.

New runs prefer the latest succeeded forecast recorded by the quote timestamp
and strictly before kickoff. When none is eligible, the default
`recorded_then_reconstructed` mode rebuilds the Ridge forecast from strictly
earlier completed contests. Each immutable ledger row labels its forecast
origin (`recorded`, `reconstructed`, or `unavailable`), reason, quote-time
source cutoff, reconstruction time, model/config/data hashes, and a reference
to the score-only training snapshot. Reconstructed forecasts are never inserted into the
pregame-capture table and their actual computation time is never backdated.
Legacy runs without a saved mode remain `recorded_projections_only`; their
ledgers are not rewritten. Every pre-kickoff
snapshot produces a distinct immutable ledger row per market and bookmaker,
and a unique run/snapshot/market key prevents duplicate counting within a
run. Repeated snapshots are separate $1 wagers but are correlated exposures,
not independent games. Baselines are the unique moneyline favorite per quote
(equal odds mean no unique favorite) and the explicitly labeled always-home
spread. A model spread pick requires exactly opposite home/away lines and a
valid price on the selected side. Invalid odds do not become bets. Settlement
uses Decimal American-odds payouts, reports pushes separately, leaves
cancellations/unknown outcomes unsettled, and does not assume a moneyline tie
rule. Actuals use the currently stored final-score revision; the source scores
table does not retain historical revisions.

Run creation freezes a database timestamp and maximum snapshot ID. Only
past contests and quotes within that boundary enter the run; later quotes
and future games cannot join a resumed batch. Settlement uses currently stored
valid completed scores captured by that run. Reconstructed training uses
current stored final-score revisions from contests kicked off at least 24 hours
before each quote, with strict earlier-kickoff and chronological evaluation
rules. This guard is only a conservative availability proxy: score history has
no versioned historical vintages, so a score corrected after the quote can
still leak into training. The ledger records score update timestamps and the
full score-only training snapshot, and run summaries explicitly disclose this
limitation. Treat reconstructed results as scenario backtests, not
point-in-time proof. Missing or ambiguous source data remains unavailable and
is never replaced with a fabricated forecast. A new run is required to include
new results or score corrections.

Summaries break out recorded/reconstructed/unavailable rows and settled $1
stakes and P/L by forecast origin. A displayed zero profit with settled wagers
is an actual zero net gain; when no model wagers were possible, the UI states
that instead of implying the model earned zero.

Comparisons report matched-row denominators for model score/margin/total errors,
spread-derived market implied margin and model edge/agreement. No market score
or total is inferred without a total line. Model and market picks are not
treated as probabilities: Brier/log loss are provided only for valid two-sided
moneylines with resolved non-tie results, and apply only to no-vig market
probabilities. Settled and unsettled stakes, wins/losses/pushes, ROI, paired
same-row P/L differences, unique games, and cumulative P/L are shown.

The API worker endpoint `POST /tasks/game-replay/tick` uses the existing
Cloud Tasks OIDC service identity. It scans at most the configured number of
upcoming games, captures initial, newly observed quote-aligned, and final
forecasts (default final window ten minutes), and processes resumable batches
of up to 50 quote snapshots for hybrid reconstruction (1,000 for legacy
recorded-only runs) and the configured number of runs per
tick. Capture scans default to 25 due games per tick. Failure attempts,
including kickoff-boundary failures that cannot be forecasts, are recorded
separately. A five-minute Cloud Scheduler configuration is provided at
[`deploy/configure-game-replay-scheduler.sh`](deploy/configure-game-replay-scheduler.sh);
it is deliberately **not** invoked by `scripts/deploy.sh`. Review the project,
Cloud Run URL, service-account invoker permission, and database grants before
an operator runs `bash deploy/configure-game-replay-scheduler.sh` with
`PROJECT_ID`, `REGION`, `SERVICE_URL`, and `TASK_SERVICE_ACCOUNT` set. No schedule is activated by deploying
the application. Without the scheduler, queued runs remain visibly queued;
capture, run, and worker failures are logged and reported rather than silently
marked successful. The capture worker does not call or duplicate the paid
odds-ingestion schedule.

Capture computes one forecast per game and cutoff, then writes distinct
initial/odds/final phase records from that forecast, retaining each insert's
actual database time. The Ridge fit accumulates the four active features per
score directly into a float64 normal matrix and uses NumPy's linear solver;
it does not allocate dense Python feature rows. The model features,
regularization, chronological evaluation, and eligibility rules are unchanged.
The container limits numerical-library threads to one for its one-CPU runtime.
If Scheduler reports `DEADLINE_EXCEEDED`/504 or Cloud Run reports a
memory-limit termination/503, pause the job before investigating: increasing
the request deadline alone does not resolve memory pressure, and timed-out
requests may have already committed captures. Deploy fixes and verify a
bounded execution before resuming the five-minute schedule.

The manual migrations are applied in sequence; the DBA-reviewed hybrid replay
extension is
[`../Sql/market_intel/006_hybrid_game_replay.sql`](../Sql/market_intel/006_hybrid_game_replay.sql).
Apply it after 001–005; the service never applies schema changes. The original
immutable projection and ledger migration is
[`../Sql/market_intel/003_game_replay.sql`](../Sql/market_intel/003_game_replay.sql).
The normal replay runtime identity (the existing `DATABASE_USER` or
`DATABASE_URL`, not a mandatory `gameday_reader`) needs `SELECT` on
`game_tracker.games`, `game_tracker.scores`, and
`game_tracker.market_snapshots`; `SELECT, INSERT` on
`game_replay_projections`, `game_replay_ledger`, and
`game_replay_training_snapshots`; and `SELECT, INSERT, UPDATE` on
`game_replay_runs`; and `SELECT, INSERT` on
`game_replay_capture_failures`. Grant sequence usage/select for the projection,
ledger, training-snapshot, and failure-attempt identities. Do not grant
`UPDATE` or `DELETE` on projection, ledger, training-snapshot, or capture-failure
tables. If a separate Gameday reader is configured, it remains read-only and
needs the existing Gameday source-field grants; replay writes use the normal
runtime identity.

Injuries are contextual citations, not numeric model adjustments. Only
currently active, non-deleted report signals that analysts approved and whose
team alias is `auto_accepted` are shown. Their observation timestamps must be
at or before the request cutoff. Explicit `affected_game_date` signals apply
only to that UTC game date; undated signals are limited to a seven-day
lookback and labeled. Pending aliases/signals are never silently consumed.

The corrected, standalone
[`../Sql/market_intel/002_gameday_intel.sql`](../Sql/market_intel/002_gameday_intel.sql)
migration replaces the legacy Gameday view with a game-label/injury view and a
separate `gameday_market_quotes` view for the latest per-book snapshots; score
labels are never repeated across bookmaker rows. Both retain game identity,
UTC kickoff, and sport, and injury lists are independently aggregated. The old
view definition was removed from
`ncaa_entity_embedding.sql` so rerunning the embedding workflow cannot restore
the unsafe team/date join. The service does not apply the migration; have a
database administrator review and apply it manually when desired. API queries
currently read base tables directly and do not depend on the view.

For least privilege, configure `GAMEDAY_DATABASE_USER` or
`GAMEDAY_DATABASE_URL` for a dedicated read-only identity rather than letting
Gameday use the analyst application's report-writer identity. A DBA can create
a `NOLOGIN` `gameday_reader` role, grant it schema `USAGE` on `game_tracker`
and `market_intel`, and grant column-level `SELECT` only for these fields:

* `game_tracker.games`: `game_id, commence_time, sport_key, home_team, away_team`
* `game_tracker.scores`: `game_id, home_score, away_score, completed, last_update`
* `game_tracker.market_snapshots`: `snapshot_id, game_id, bookmaker_key, snapshot_timestamp, home_spread, home_spread_price, away_spread, away_spread_price, home_h2h_price, away_h2h_price`
* `game_tracker.bookmakers`: `bookmaker_key, title`
* `market_intel.injury_signals`: `signal_id, document_id, document_version, player_name, team_name, status_normalized, claim_state, confidence, evidence_quote, observed_at, report_published_at, affected_game_date, game_link_status, review_status, reviewed_at`
* `market_intel.news_documents`: `document_id, version, title, canonical_url, source_url, publisher, is_current, deleted_at, processing_status` (not extracted or permitted text)
* `market_intel.team_name_lookup`: `signal_team_name, review_status, candidate_rank, game_team_id, refreshed_at`
* `market_intel.game_team_embeddings`: `team_id, team_name`

Grant `gameday_reader` membership only to the dedicated runtime identity. Do
not grant write, DDL, or embedding permissions. In local development, if the
Gameday-specific variables are omitted, it reuses the existing
`DATABASE_URL`/`DATABASE_USER`; the transaction remains read-only, but that
fallback is not the recommended production privilege boundary.

## Read-only pipeline monitoring

The **Pipelines** tab uses the same Google ID-token verification and team
allowlist as the analyst endpoints. It has no ingestion, retry, timer, service,
or deployment controls. The authenticated API is:

* `GET /api/v1/pipelines/summary`
* `GET /api/v1/pipelines/runs?pipeline=odds&status=skipped&start_date=2026-10-01&end_date=2026-10-16&limit=25&offset=0`
* `GET /api/v1/pipelines/runs/{run_id}` (UUID; missing runs return 404)

Pipeline and status filters are enums; UTC dates filter run start times, with
an inclusive end date. History defaults to the last 30 days (or the 30 days
before an explicit end date), pages are limited to 100 rows, and offsets to
10,000. Responses expose `has_more`; narrow dates to browse deeper history.
The repository is independently injectable as `create_app(pipeline_repository=...)`.
It uses the existing `Database` connection factory, read-only transactions,
five-second statement timeouts, parameterized queries, and a 15-second
in-process summary cache. Explicit response models are included in OpenAPI;
invalid repository output also returns a safe 503. Authentication is checked on **every** request,
including cache hits; HTTP responses use `Cache-Control: no-store`.
Missing schema/grants and database failures return a generic 503, never a DSN,
raw provider error, collector error, or exception message.

Schedule health and fetch freshness are independent. Odds evaluate daily at
12:15 UTC with grace through 12:30; the target is the latest elapsed noon.
Scores evaluate every quarter hour and become overdue when the last evaluated
slot is more than 20 minutes old. Their successful API
fetch cadence is 15 minutes with active games, otherwise 60 minutes, plus five
minutes of fetch grace. Active means commenced within the past six hours,
not in the future, and `completed IS NOT TRUE` (including missing scores).
Older unresolved games and future games have separate coverage counts.
Runs still marked running after ten minutes display `interrupted_unknown`;
monitoring never rewrites their database status.

Latest attempts/skips are separate from successful fetches and positive
committed writes. Fetches require an `api_fetched_at` metric, even when a later
database write fails; a successful response is not proof of committed data.
Write times prefer `write_committed_at`; older run telemetry falls back to
recorded finish/start times. Last writes require a successful run and positive actual
`games_written`, `snapshots_written`, or `scores_written` counts. Existing
historical game/snapshot rows are **not** evidence of a pipeline fetch or write.
Coverage shows the latest snapshot and distinct games/bookmakers at that
snapshot, scoped to NCAAF like the live-game gate. Quota is the latest global observation across both pipelines
(shared provider key), with observation time; absent values remain unknown,
not zero. No host observation means unknown, not disabled; systemctl timer
and service string states are preserved. Host observations older than five
minutes are labeled stale, and collection-error presence is explicit.

The dashboard automatically refreshes every 60 seconds only while the
Pipelines tab and browser document are visible, with a manual refresh button.
Failed refreshes retain clearly labeled last-known data. Expired/rejected
tokens clear monitoring data, hide the workspace, and stop refreshes.
All telemetry rendering uses text nodes, not HTML interpolation.

### Migration and permissions deployment order

1. A database administrator applies
   [`../Sql/pipeline_ops/001_observability.sql`](../Sql/pipeline_ops/001_observability.sql)
   to the existing database. The web service does not apply migrations.
2. Grant the monitoring runtime database identity membership in
   `pipeline_ops_reader` (a NOLOGIN role). It needs schema USAGE and SELECT
   on `pipeline_ops.runs`, `pipeline_ops.host_observations`, and existing
   `game_tracker.games`, `game_tracker.scores`, and
   `game_tracker.market_snapshots`. The migration grants the reader those
   table privileges. Do not grant the web identity the writer role for this
   feature; existing analyst permissions remain separate.
3. Deploy instrumented ingestion with its separate `pipeline_ops_writer`
   permissions, then the host observation collector. Until installed,
   run/fetch/host evidence is unknown. The collector should emit only the
   documented timer/service states and sanitized error categories.
4. Deploy this dashboard/API after the schema and reader membership are in
   place. No production migration or deployment is performed by tests.

Run the focused offline checks with
`uv run pytest tests/test_pipeline_observability.py tests/test_pipeline_dashboard.py tests/test_api.py`.
Real PostgreSQL coverage is opt-in: apply the game and telemetry schemas to
a disposable empty database, set `PIPELINE_TEST_DATABASE_URL`, and run
`uv run pytest tests/test_pipeline_postgres.py`. These tests seed and remove
fixture rows and exercise the `pipeline_ops_reader` role. Never point that
variable at a production database. Browser smoke validation uses fake local
identity verification; production Google login/IAM and VM state require
deployment checks.

### Canonical Gameday / Gamehut contests (manual migrations 004–005)

Apply [`../Sql/market_intel/004_canonical_contests.sql`](../Sql/market_intel/004_canonical_contests.sql)
**manually, once, after 002 and 003**, before running this version of the application.
It changes only shared views/functions and adds nullable provenance columns to the
replay ledger. It does not mutate games, scores, snapshots, projections or existing
ledger rows. No automatic migration, production deployment, embedding call or cloud
change is performed. Existing ledgers remain immutable: **create a new replay run**
to see reconciled results; retrying an old run never rewrites existing ledger rows.

Then apply
[`../Sql/market_intel/005_overnight_contests.sql`](../Sql/market_intel/005_overnight_contests.sql).
This replaces only the canonical view and preserves its columns, dependent views
and grants. It supersedes 004's UTC-date/one-hour matching policy.
Then apply
[`../Sql/market_intel/007_contest_24_hour_window.sql`](../Sql/market_intel/007_contest_24_hour_window.sql)
after 006 to widen both the kickoff gap and maximum cluster span to **24 hours**.
This preserves existing view grants and immutable results; create a new replay
run to evaluate the expanded matches. No application deployment is needed if
the application already consumes the canonical views.

`canonical_contests` and `contest_source_mapping` match exact sport, exact home
team and exact away team, clustering source kickoff instants **across midnight**
with gaps of at most 24 hours. No fuzzy names, swapped sides, completion dates,
score update dates, or server-local dates determine membership. The `canonical_contest_id`
hashes the teams, sport and earliest source kickoff expressed in UTC;
`game_id` remains a source-table-compatible representative
(lexicographically first ID). All source IDs and their original stored scheduled
times are exposed as provenance. A NCAAF cluster's **total span must not exceed
24 hours**; chains spanning longer, missing identities and multi-source other
sports are explicitly ambiguous, not valid training labels. Gaps over 24 hours
start separate contests, including subsequent-day rematches. The match window
bounds kickoff revisions, not game duration: a game may finish or receive its
final score the next day without being split. Date filters use the earliest
source kickoff's UTC date; betting eligibility uses the earliest source/captured
kickoff instant. Newly added earlier source schedules can change the computed
identity; immutable ledger provenance retains what a prior run used.
This is a bounded reconciliation policy, not proof that all nearby records are
the same event: genuinely distinct same-side contests within 24 hours cannot
be distinguished without provider event identity metadata and need review.

`contest_scores_at(cutoff)` selects one complete, nonnegative, latest eligible score
**row** across those sources, never independent home/away maxima. Disagreeing
eligible complete score pairs produce `ambiguous_score`, null actuals and pending
settlement, with an explicit ambiguous summary/UI notice. Future score updates
are excluded. As before, only the currently stored score revision is available;
neither overwritten historical scores nor overwritten source kickoff times can
be reconstructed. Approved injury signals retain the original alias approval,
review time, observation/published time, exact UTC date/seven-day undated policy,
and current-document/deletion checks.

Gameday list/load/history use the shared canonical and cutoff surfaces: one row
per contest trains the model. `gameday_market_quotes` still provides the latest
eligible quote per bookmaker, now across all contest sources. The separate
`gameday_quote_history` exposes **every snapshot** to replay. Pregame eligibility
uses the exact snapshot instant strictly before the earliest source kickoff,
not a day-only comparison; recorded earlier kickoff boundaries also exclude
quotes after a revised original boundary. Recorded projections must have actually
been generated by the quote time and before both their captured kickoff and the
conservative contest kickoff. Safe earlier forecasts under a different source ID
remain eligible; newly computed forecasts are never copied into earlier quotes.

The legacy `gameday_intel_l3d` keeps its flattened historical quote columns and
JSON injury arrays, with provenance/status columns appended. Each snapshot
appears once, scores are reconciled, and home/away injury arrays are independently
filtered at that quote's exact timestamp, including approval/deletion checks.
There is no new date-window restriction. Use `gameday_intel` for one-row-per-contest
training, `gameday_market_quotes` for latest quotes, and `gameday_quote_history`
for every historical snapshot; do not train on the flattened quote rows.
The leading columns of
`gameday_intel` and `gameday_market_quotes` retain their 002 contracts, with
provenance/status columns appended. Migration drops no dependent objects with
CASCADE; administrators must resolve any independently installed dependent
legacy views before applying it.

Regrant `USAGE` on `market_intel`, `SELECT` on `canonical_contests`,
`contest_source_mapping`, `gameday_quote_history`, `gameday_intel`,
`gameday_source_intel`, `gameday_market_quotes`, `gameday_intel_l3d`,
`contest_replay_projections`, and `contest_capture_failures` to the appropriate
existing Gameday/replay runtime identities. Grant `EXECUTE` on
`market_intel.contest_scores_at(timestamptz)` and
`market_intel.contest_injuries_at(text,timestamptz,timestamptz)` and their required source-table SELECT
privileges (the function is security-invoker), retaining existing replay table
INSERT/run UPDATE and sequence privileges only for the replay writer. Renaming
the old injury view preserves its grants, but the replacement `gameday_intel`
needs explicit grants. The existing l3d grants survive `CREATE OR REPLACE`.
No grants are applied automatically.

For the Arizona-home / TCU-away November 7 split-ID regression, 59 pregame
snapshots now yield 118 quote/market ledger rows and a whole 29–28 score row,
even though the odds-only and score-only IDs differ. If no forecast was recorded
before those quotes, all model rows are explicit no-wagers. Captures beginning
November 8 cannot be backdated. Empty filtered runs expose `no_eligible_rows`
and a reason; zero totals alone are not presented as evidence of a valid replay.
Each new run freezes `replay_as_of` and `maximum_snapshot_id`.

Local validation: use an **empty disposable PostgreSQL database only**, set
`CANONICAL_TEST_DATABASE_URL`, then run
`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest tests/test_canonical_postgres.py`.
The opt-in fixture installs base schemas, metadata-only embedding table stand-ins,
and migrations 002–005 without invoking embedding integrations. It checks split
IDs, all versus latest quotes, one-row training, source projections, ambiguity,
UTC boundaries, frozen quotes/scores, immutable ledgers, captures and injuries.
The database is disposable and must be destroyed after verification.

### Gameplan: upcoming immutable paper plans

Gameplan is the upcoming-games workspace; Gamehut remains historical analysis.
All endpoints use the existing Google verified-email allowlist and `no-store`
responses. Saved plans and previews are additionally restricted to their creator
(the signed-in verified email), including Gamehut's saved-plan results action.
No orders, production writes, cloud calls, or automatic migrations are introduced.

**Manual prerequisite:** an administrator must review and apply
[`008_gameplan.sql`](../Sql/market_intel/008_gameplan.sql) after 001–007 in the
intended environment. Deployment does **not** apply it. Keep the migration
administrator as owner of the fixed-body, fixed-search-path
`SECURITY DEFINER` lock function; PUBLIC execute is revoked. For the existing API
writer identity, grant schema `USAGE`, `SELECT, INSERT` on
`market_intel.gameplan_previews` and `market_intel.gameplans`, and `EXECUTE` on
`market_intel.gameplan_lock_sources()`. Retain the existing replay source-view
SELECT and `contest_scores_at(timestamptz)` EXECUTE/source SELECT privileges.
No sequence grants are needed (UUID keys). Do **not** grant UPDATE, DELETE,
TRUNCATE, ownership, or trigger-management rights on these snapshots, or new
source-table UPDATE permissions. The narrowly scoped lock function prevents
source ingestion/canonical-boundary changes during short save validation without
giving the application permission to modify source data. Save lock/statement
waits are bounded to 15 seconds; transient contention returns a sanitized 503
and can be retried with the same idempotency key.

Workflow:

1. Open **Gameplan**, filter team/UTC date/exact kickoff, bookmaker keys
   (comma-separated multi-select or blank for all), moneyline/spread, quote
   as-of/latest/all, side agreement, freshness, and forecast availability.
   Expand a collapsed contest to inspect scores, forecast margin/version/config,
   independent forecast-generation and quote timestamps, American prices,
   source IDs/provenance, and bookmaker-specific cover sides.
2. Select individual valid rows or all valid rows in a contest. Review the
   row/bookmaker/snapshot/unique-contest exposure summary, supply a name, and
   confirm. In all-snapshots mode, separately confirm repeated $1 stakes.
   Unknown/missing/invalid picks cannot silently become model wagers.
3. **Save immutable paper plan**. The server persists a principal-scoped preview,
   expires it after 15 minutes, and saves only its exact selected rows, forecast,
   configuration, training cutoff/data/hash, odds, kickoff and source identity.
   Actual database-clock kickoff, quote membership/time, grouping/provenance and
   quote contents are revalidated. Changes return 409, never a silently rebuilt
   forecast. Newly arriving quotes do not replace a still-valid selected frozen
   snapshot. A retry of a successful save returns the original plan, even after
   kickoff; reusing its key with a different request returns 409. Concurrent
   identical submissions cannot create duplicate exposure.
4. Saved-plan **New immutable version** requires a new reviewed preview and
   creates a new plan with `parent_plan_id`; the parent never changes.
   **View results in Gamehut** uses the exact frozen selections, not Gamehut's
   reconstructed/hybrid forecast machinery. Current final-score revisions are
   explicitly as-of/provenance labeled, and recomputing results never updates a
   saved plan. Ambiguous/missing/remapped source identities are unresolved;
   contests awaiting an eligible final score are pending, including in-progress
   games. Unsettled P/L is unavailable, not zero.

Moneyline baseline means the unique valid odds favorite (ties unavailable).
Spread baseline is an explicitly labeled **always-home benchmark**, not a
market prediction. Only exact opposite two-sided lines and valid selected prices
produce a spread pick. Conditional Decimal net gains/losses are for $1 stakes,
not statistical EV or calibrated probabilities. Feasible paired scenarios use
the same quote and cannot show both opposing selections winning; integer-line
spreads can push, half-point spreads cannot. Results include model
match/mismatch/push/unresolved/pending, baseline results, paired same-row P/L,
and agreement/disagreement/unavailable group splits. Totals remain unavailable.
News is not a numeric adjustment.

**Chronology:** a preview computes one *current* point-in-time live forecast
using finals actually recorded by its training cutoff. Selecting earlier odds
does not backdate the forecast: it is a non-executable paper scenario captured
now at displayed historical odds. Historical hybrid reconstruction is never
used for upcoming forecasts. Quote freshness is measured at preview time (15
minutes), not at the earlier quote as-of.

API:

* `POST /api/v1/gameplan/preview` — filters plus `limit` (1–25, default 10) and
  `offset`; returns `preview_id`, immutable rows, shared training snapshots,
  exposure summary and `pagination.total_contests/next_offset/row_limit`.
* `POST /api/v1/gameplan/plans` — `preview_id`, unique `row_keys`, `name`,
  `idempotency_key`, optional `parent_plan_id` and `confirm_all_snapshots`.
  Client forecasts/configuration/odds are forbidden.
* `GET /api/v1/gameplan/plans?limit=25&offset=0` — creator-scoped pagination;
  optional `name`, timezone-aware `created_from` and `created_to`.
* `GET /api/v1/gameplan/plans/{id}` — original frozen plan.
* `GET /api/v1/gameplan/plans/{id}/results` — current actuals versus frozen plan.

Bounds are explicit, not hidden truncation: paginate all contests, at most 25
per preview, 2000 snapshots per contest and 2000 quote/market rows per preview
(413 requires narrower filters/page size). The UI uses 10-contest pages;
selections belong to one preview page and clear when page/filter changes, so
save that page before continuing. Training uses the most recent 5000 visible
final contests with `training_window_limit/limited` disclosed. History is read
once per preview and fit/evaluation/training snapshots are shared across its
contests, not one dense fit per quote. There is no global unbounded model cache.
Immutable previews accumulate; a retention/archive policy is an explicit future
administrative decision, not an automatic deletion of audit evidence.

Local regression tests add `tests/test_gameplan.py` and Gameplan cases in
`tests/test_canonical_postgres.py` (fixture now installs migrations 002–008).
They exercise actual PostgreSQL psycopg2 and pg8000 writes/reads, API auth and
validation, split source IDs, snapshot filters/pagination, freeze/immutability,
concurrent idempotency, expiry, database-clock kickoff rejection, and frozen
results with later quote/score revisions. Use only disposable test databases:

```bash
PYTHONDONTWRITEBYTECODE=1 \
CANONICAL_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55439/canonical_test \
PIPELINE_TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:55439/pipeline_test \
.venv/bin/python -m pytest -q
```

The canonical database must start empty; the separate pipeline database must
first have `Sql/setup_bb_historical_odds.sql` and
`Sql/pipeline_ops/001_observability.sql` installed. This includes the existing
dashboard JavaScript syntax check; no deployed browser or production
authentication is required for offline validation.
