# Market Intelligence Service

An independent Python service for the NCAAF injury/availability MVP. It does
not run or modify commands in `odds-pipeline`.

## Local split-service development

Gametime, Gameplan, Gamehut, and public Playerintel can run as independently
configured services, alongside MI core, behind a path-preserving gateway. The default deployment
remains the existing monolith. See the [local Compose and Kubernetes guide](deploy/split/README.md)
for service boundaries, isolated smoke tests, development Cloud SQL setup,
and the validation limitations. No production migration is enabled by this change.
For a separate Pulumi workload stack targeting an existing GKE cluster, see the
[Pulumi deployment guide](deploy/pulumi/README.md).
See [Playerintel setup](deploy/split/PLAYERINTEL.md) for its public injury page,
source-scoped automatic approval, manual database migration, and suspended
six-hour ingestion schedule.
The same React UI provides subscriber-only **askDilzafer** on PlayerIntel and upcoming
Gametime cards. It uses a separately configured PlayerIntel Vertex RAG corpus,
current report eligibility, source citations and explicit insufficient-evidence
answers; [activation and safeguards](deploy/split/PLAYERINTEL.md#askdilzafer-upcoming-game-subscriber-only-rag-chat)
are manual and do not alter forecasts.

### Source layout by container

```text
src/market_intelligence/
├── api.py                  # Shared composition/lifecycle; no business handlers
├── main.py                 # Existing monolith / MI_SERVICE entrypoint
├── shared/                 # Config, database, auth, subscriber access, source/extraction helpers
├── domain/                 # Reused forecasts, replay calculations, plans and risk models
└── services/
    ├── core/               # Analyst routes, accounts, processing, storage/RAG, training
    │   ├── main.py
    │   ├── routes.py
    │   ├── accounts.py
    │   ├── contracts.py
    │   └── static/
    ├── gametime/           # Game and quote-history routes
    │   ├── main.py
    │   └── routes.py
    ├── gameplan/           # Preview/save routes
    │   ├── main.py
    │   └── routes.py
    ├── gamehut/            # Saved-plan reads and results routes
    │   ├── main.py
    │   └── routes.py
    └── playerintel/        # Public reader and separately scheduled ingestion job
        ├── main.py
        ├── routes.py
        ├── repository.py
        ├── policy.py
        ├── askmike.py
        ├── rag_repository.py
        ├── rag_sync.py
        └── ingestion.py
```

Each split container uses `market_intelligence.services.<service>.main:app`.
The shared image's default command remains `market_intelligence.main:app` for
the existing deployment. Shared/database and domain logic are not copied
between services: Gameplan and Gamehut use the same plan tables and domain
repository, while Gametime and core replay reuse the same forecast calculations.
Shared/domain modules do not import service implementations.
PlayerIntel's public UI lives in the existing
[CFB React frontend](../cfb-predictor/frontend/README.md#public-playerintel),
not in the Python image. Its legacy page route redirects when
`PLAYERINTEL_FRONTEND_URL` is configured; its public JSON API remains service-owned.

Python imports now use these package paths; the former flat business-module
paths are not compatibility aliases. Weekly training runs with
`python -m market_intelligence.services.core.weekly_training`, and Playerintel
ingestion with `python -m market_intelligence.services.playerintel.ingestion`.
The scripts and split deployment commands use the new paths. API URLs, request
schemas, and database structures are unchanged by this source reorganization.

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

### Staged subscriber account foundation

The optional subscriber signup and login endpoints use a verified Google subject as the stable
identity and require a staff-preapproved verified email on first signup. Signup records the
paper-only acknowledgement. Login and signup both reject revoked approvals. Accounts are separate
from the analyst team allowlist; having an account does not grant analyst or CFB access-code bypass, create a
portfolio, or enable wagering. Google tokens are verified on each subscriber endpoint request.

Active subscribers can use the unified Gameintel frontend through these separately
authorized routes:

| Method | Subscriber route | Purpose |
|---|---|---|
| GET | `/api/v1/subscribers/gameday/games` | Scheduled and recently started canonical games |
|     |                                | Supports `limit` (1–100), `offset` and a timezone-aware `as_of` snapshot; responses include `next_offset` and `truncated` |
| GET | `/api/v1/subscribers/gameday/games/{game_id}` | Shared Gameday score/quote analysis |
| POST | `/api/v1/subscribers/gameplan/preview` | Server-owned paper scenario preview |
| POST | `/api/v1/subscribers/gameplan/plans` | Freeze selected eligible scenarios |
| GET | `/api/v1/subscribers/gameplan/plans` | List this subscriber's plans only |
| GET | `/api/v1/subscribers/gameplan/plans/{plan_id}` | This subscriber's frozen plan |
| GET | `/api/v1/subscribers/gameplan/plans/{plan_id}/results` | Gamehut current actual results |

Every route verifies Google identity and checks the account's active invitation.
Plan ownersh.ip is derived server-side as `subscriber:<subscriber UUID>`, never taken
from request input or mutable Google email. The existing Gameplan repository enforces
preview, parent-plan and saved-plan ownership, immutable snapshots, source revalidation,
expiry/kickoff bounds and idempotency for both workflows. Staff routes keep their
original allowlist and email ownership. No global Game Replay or Gameadmin endpoints
are opened to subscribers.

Before enabling the proxy, an administrator must review and manually apply
[`../Sql/market_intel/010_subscriber_accounts.sql`](../Sql/market_intel/010_subscriber_accounts.sql).
Grant the runtime role `USAGE` on `market_intel`, `SELECT` on
`subscriber_invitations`, and `SELECT, INSERT` on `subscriber_accounts`; do not grant runtime
permission to change invitations. An administrator preapproves an email by inserting its normalized
lowercase address into `subscriber_invitations`; set `active = false` to revoke access. Handle
approval changes through a trusted administrative process, not the public API.

Before applying migration 010, an authorized administrator should verify the intended
database, the applied migration state, and whether either new table already exists; stop
on partial or unexpected state. In `bettor_db`, the following commands show table presence:

```sql
SELECT current_database(),
       to_regclass('market_intel.subscriber_invitations'),
       to_regclass('market_intel.subscriber_accounts');
```

After review, apply the migration once, then grant the runtime role and insert the
confirmed email. Replace the placeholder with the verified email; `DO NOTHING` avoids
silently reactivating a revoked invitation:

```sql
GRANT USAGE ON SCHEMA market_intel TO "market-intel-runtime-648@ac215-l3d-labs.iam";
GRANT SELECT ON market_intel.subscriber_invitations TO "market-intel-runtime-648@ac215-l3d-labs.iam";
GRANT SELECT, INSERT ON market_intel.subscriber_accounts TO "market-intel-runtime-648@ac215-l3d-labs.iam";
INSERT INTO market_intel.subscriber_invitations (email)
VALUES (lower(btrim('VERIFIED_GOOGLE_EMAIL')))
ON CONFLICT (email) DO NOTHING;
```

Verify the actual database user and grants rather than assuming Cloud SQL IAM access
provides database administrator privileges. On 2026-11-26, activation inspection found
both subscriber tables already present and owned by `better_bettor`; migration 010
was not reapplied. The subscriber backend is deployed as `market-intel-00017-nem`.
At that initial inspection the confirmed `liliwei365@gmail.com` invitation was absent,
and runtime grants were broader than intended. The user subsequently confirmed working
signup/login; the 2026-11-26 subscriber-tools release verified the selected account has an
active invitation. The backend is now `market-intel-00020-les`; see the
[activation record](../cfb-predictor/docs/cloud_run_deployment.md).

The CFB orchestrator's `SUBSCRIBER_API_URL` and `SUBSCRIBER_SERVICE_AUTH` settings connect the
frontend to these endpoints; see the [Gameintel frontend README](../cfb-predictor/frontend/README.md).
The migration, IAM grants, and deployments are not applied by application startup.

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
coverage is measured on the later test period. A separate `research_probability` field
reports current empirical home/away/tie estimates when at least 100 chronological
calibration-period residuals are available. Each latest bookmaker quote can also expose
research home/away/push cover estimates for its own spread. These are exploratory,
unvalidated estimates, not calibrated probabilities; the calibrated `probability` remains
null, and the estimates do not change Gameplan, approval, or wagering behavior. The score
records are current stored revisions, not a full historical data-vintage replay.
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

Gametime list, detail and history use the same eligibility policy: display the
kickoff attached to the most recently observed source snapshot no later than
the request time, or fall back to the conservative kickoff if none exists.
Equal observation times choose the earlier kickoff, then source ID. This is a
source-reported schedule, not an independently verified one; conflicting
source/captured times are flagged. The display time controls scheduled/started
status and visibility until six hours after that time, unless one unambiguous,
nonnegative completed score is already known. Conflicting scores do not establish
a final. Started means the reported kickoff has passed, not that live status is
known. Times and comparisons are UTC instants; clients display local time.

The original canonical `commence_time` remains the conservative cutoff for
pregame quotes and immutable replay/plan eligibility, even when the displayed
schedule is later. Analysis computed after that cutoff is current analysis, not a
frozen pregame forecast; it may include score revisions available after the cutoff.
No live odds or score are implied. One row per contest trains the model.
`gameday_market_quotes` still provides the latest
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
and migrations 002–009 without invoking embedding integrations. It checks split
IDs, all versus latest quotes, one-row training, source projections, ambiguity,
UTC boundaries, frozen quotes/scores, immutable ledgers, captures and injuries,
plus the weekly agent's manual approval, duplicate-exposure, bankroll-reservation,
settlement and append-only record lifecycle.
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
   saved plan. If source-game IDs later change, results may reconcile by exact
   sport and oriented home/away names plus UTC kickoff calendar date within one
   day on either side, but only when exactly one current canonical contest
   matches. Missing/ambiguous composite identities remain unresolved. Contests
   awaiting an eligible final score are pending, including in-progress games.
   Unsettled P/L is unavailable, not zero.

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
* `POST /api/v1/gameplan/plans` — `preview_id`, `name`, `idempotency_key`,
  optional `parent_plan_id` and `confirm_all_snapshots`, plus exactly one of
  unique legacy `row_keys` (MI picks) or unique `selections` objects containing
  `row_key` and `side` (`home` or `away`). Each selected side is a separate $1
  paper wager, validated against the server-owned snapshot and frozen with its
  own price. Wager picks, outcomes, net and summary fields are separate from
  the model and baseline fields; older plans remain unchanged. An optional
  `comparison_snapshot` stores bounded, client-supplied GI and MI research
  scores and probabilities as unverified display metadata for one selected
  contest and its selected row keys. It is included in the idempotency hash,
  is separate from the server-owned forecast, and never affects wagers or
  settlement. Client-provided settlement forecasts, configuration and odds
  remain forbidden.
* `GET /api/v1/gameplan/plans?limit=25&offset=0` — creator-scoped pagination;
  optional `name`, timezone-aware `created_from` and `created_to`, and `team`
  (case-insensitive literal substring of a frozen home or away team name).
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
`tests/test_canonical_postgres.py` (fixture now installs migrations 002–009).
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

### Separate application and model releases

`bash scripts/deploy.sh` remains the application build/deploy command. It uses
`--update-env-vars` so existing model settings and other unlisted environment
variables survive an app release. Its existing auth and Cloud Tasks queue
configuration behavior is unchanged; review those settings before running it.
It does not train models, select an artifact, or run database migrations.

Release a model separately, using the same installed application code for
artifact validation:

```bash
bash scripts/deploy-model.sh \
  --project ac215-l3d-labs --region us-east1 --service market-intel \
  --model-uri "gs://BUCKET/TRAINING_OUTPUT/model.json" \
  --sha256 "EXPECTED_64_CHARACTER_LOWERCASE_SHA256" \
  --strategy linear_contextual_ts \
  --mode research
```

The script uses the current `gcloud` identity for storage and Cloud Run access.
It downloads and checks the artifact hash, validates the selected strategy
with the application loader, and copies it to a content-addressed release
object in the same bucket without overwriting an existing object. An existing
release is downloaded and hash-checked before reuse. Restrict write/delete
access to release objects; the application currently reads by object name,
not a generation-pinned URI, so a content-addressed name alone is not a storage
immutability guarantee.

It updates only `BETTING_AGENT_MODEL_PATH` and `BETTING_AGENT_STRATEGY`, stages
a **no-traffic** Cloud Run revision, and prints its promotion command. It does
not rebuild the app, alter authentication, train, or promote an artifact's
evaluation status. The runtime needs object-read permission. The deployed app
must already support the selected artifact schema.

Inspect the staged revision through an authorized tagged URL or revision
testing workflow, verify authenticated `/api/v1/betting-agent/model` and paper
recommendation behavior, then run the printed traffic command. A health check
or 401 alone is not proof the model loaded. For rollback, route traffic to the
previous revision; it retains the previous code and model configuration.
`--mode research` requires a research-only artifact and keeps actionable
recommendations blocked. `--mode approved-paper` requires the existing loader's
promotion checks to pass; it does not override them or enable real wagers.
Both current trained artifacts remain research-only.

### Weekly risk-aware paper betting agent

The weekly agent is a separate, authenticated research/paper workflow; it does
not alter Gameplan's existing $1 plan semantics. The API accepts only moneyline
and spread paper rows. Its learned action space is abstention or 1–5 integer
$1 units per opportunity. This finite action bound is **not a risk guarantee**;
the model remains an initial research prototype. A human
must explicitly approve paper intent. The execution provider is unset and all
real execution is blocked. Approvals create immutable audit records; they do not
place orders or call a provider.

Every owner has one $100 portfolio across daily refreshes. The independent
serving gate recomputes proposed exposure together with existing unsettled
commitments over the rolling next seven days. It only approves when estimated
95% weekly CVaR is no more than $30; this is a model-based risk threshold, **not
a hard maximum-loss guarantee**. If existing or proposed exposure breaches the
estimate, no new bets are approved; otherwise the gate can reduce a proposed
quantity to an affordable, risk-eligible integer. Current commitments reserve bankroll. A
sampled contest outcome is shared across its moneyline/spread/book rows;
different contests are approximated as independent, and CVaR remains an
estimate. The UI presents these limitations and portfolio results separately
from saved Gameplan plans.

All routes below require the existing Google verified-email team allowlist:

* `GET /api/v1/betting-agent/model` — model status and promotion-gate evidence.
* `POST /api/v1/betting-agent/recommendations` — a bounded next-seven-day
  preview with an idempotency key.
* `GET /api/v1/betting-agent/recommendations/{id}` — owner-scoped immutable
  recommendation.
* `POST /api/v1/betting-agent/recommendations/{id}/approve` — selected
  recommendation row keys, a unique idempotency key, and explicit
  `confirm_paper_only: true`.
* `GET /api/v1/betting-agent/portfolios/{id}/results` — reserved/settled
  bankroll, pending or unresolved outcomes, and provenance.

Recommendations and approvals are immutable and idempotent. Approval rechecks
quote identity, kickoff, bankroll, rolling risk, and duplicate exposure within
the database transaction; only server-frozen, risk-approved quantities can be
selected. A changed gate rejects approval rather than silently resizing it.
Client requests contain row keys, not quantities. An
unresolved prior result blocks subsequent approvals rather than being treated
as a win, loss, or zero. Final-score revisions cannot settle a bet before
kickoff. The source mapping and revision are returned with settlement results.

**Manual database prerequisite; not applied by deployment:** after explicit
administrative approval, apply
[`009_weekly_betting_agent.sql`](../Sql/market_intel/009_weekly_betting_agent.sql)
only to the intended environment, after 001–008. The migration creates
append-only portfolio, recommendation, approval, and paper-bet tables. Grant
the API runtime role only `SELECT, INSERT` on these four tables and retain its
pre-existing read access to canonical contests, quote history, and
`contest_scores_at(timestamptz)`. Do not grant UPDATE, DELETE, TRUNCATE,
ownership, or trigger-management rights. This task did not apply the migration
to production or modify any deployed Cloud Run service.

#### Training, evidence, and promotion

The forecast layer uses chronological score-margin-only history with a
24-hour completion guard, followed by chronological probability calibration.
The CFB regression CSV is not used as a pregame input because its numeric
features contain same-game statistics. Historical final scores are available
only as current revisions, so this dataset is explicitly
`current_revision_backtest`, **not** a point-in-time historical score-vintage
backtest. The immutable snapshot excludes unresolved/ineligible mappings.
Models that fail calibration, held-out sample/week, observed or modeled CVaR,
training-risk uncertainty, benchmark, or week-block uncertainty gates remain
research-only and cannot be served for approval.

For reproducible CPU training, `weekly_training` defaults to seed `42` and
3,000 Q-learning episodes and trains the linear contextual Thompson-sampling
challenger alongside the legacy policy. Its artifact records the source-dataset SHA-256,
image digest, model-data SHA-256, Python/NumPy versions, seed, episodes, vintage
policy, calibration/probability metrics, RL and EV evaluation, week-block
uncertainty, exceedances, drawdown, and promotion gates. `weekly_agent_pipeline.py`
compiles validate → train → verify components against a SHA-pinned image.
Evaluation splits on unique canonical contests, so all quotes and markets for a
contest stay together. The current benchmark, EV allocator, Q-learning matched
selector, and contextual challenger receive the same quote opportunities and
the same independent $100 bankroll, 1–5 unit allocator, shared contest-outcome
scenarios, and estimated weekly CVaR95 ≤ $30 gate. The legacy Q-learning unit
size remains a separate `q_learning` reference; `q_learning_matched` uses the
Q policy only as a selector and receives the common unit allocator. Incompatible
legacy two-action policies are blocked from serving, not translated.
The bounded training CustomJob uses one `n1-standard-2` worker, one-hour
timeouts, no retries, and Vertex AI Experiments for tracking (no W&B upload).
For a future approved run, the exporter reads the canonical score/quote views
in a repeatable read-only database transaction and writes a generation-protected
immutable GCS object:

```bash
uv run python scripts/export_weekly_agent_dataset.py \
  --credentials-file "$GOOGLE_APPLICATION_CREDENTIALS"
uv run python -m market_intelligence.services.core.weekly_training validate \
  --input-uri "$DATASET_URI" --output-uri "$VALIDATION_REPORT_URI"
uv run python -m market_intelligence.services.core.weekly_training train \
  --input-uri "$DATASET_URI" --output-uri "$MODEL_URI" \
  --validation-report-uri "$VALIDATION_REPORT_URI" --seed 42 --episodes 3000
uv run python -m market_intelligence.services.core.weekly_training verify \
  --model-uri "$MODEL_URI" --output-uri "$VERIFICATION_URI"
```

#### Linear contextual Thompson-sampling challenger

The challenger is a separate `linear_contextual_ts` strategy artifact; it does
not replace Q-learning. Configure an API instance with
`BETTING_AGENT_STRATEGY=linear_contextual_ts` to select it explicitly. The
default remains `q_learning`. The API validates the strategy ID, version,
artifact schema, feature/scaler declaration, finite posterior matrices, and
positive-definite regularized precision matrices. Missing or incompatible
challenger artifacts fail closed and never fall back to Q-learning. Until a
strategy-specific artifact and all its gates are promotable, recommendations
remain blocked/research-only. Paper preview selection uses posterior means
deterministically (no serving exploration); approval still requires manual
confirmation and cannot submit a real wager.

At each fresh pregame quote/book/market opportunity, posterior sampling in
offline evaluation selects `home`, `away`, or `abstain`. Features are bounded
and normalized from the quote-time forecast margin, calibrated side
probability, de-vigged market probability (or the selected side's implied
probability if its opposite quote is unavailable), expected net value,
logarithmic win payout, side, market, and push probability. No final score,
settled outcome, future quote, or postgame feature enters the context. The
artifact records the exact feature schema and fixed scalers. It uses a
regularized Gaussian linear reward model with a zero-mean isotropic prior and
market-implied heteroskedastic observation-variance weighting. Betting returns
are unbounded and heteroskedastic in principle; this finite-variance Gaussian
approximation is only a research model, not a calibrated generative law or a
risk guarantee. Numerical matrices are checked for finiteness and positive
definiteness before serving.

The reward is the settled net return per $1 unit (`-1` loss, `0` push, and the
American-odds net profit for a win), not correctness. Offline training is
explicitly **full-information outcome-assisted**: after a canonical contest
settles, both quoted sides' valid outcomes can update their side reward
posteriors. This is not a logged-bandit dataset and makes no IPS/OPE claim
without action propensities. Updates are released only at kickoff plus the
24-hour completion guard and are processed before a later quote cutoff; no
future labels are used. Multiple books and markets for one contest share one
fractional information weight during posterior updates and one sampled contest
outcome in portfolio risk scenarios.

Side selection and stake sizing are intentionally separate. The challenger
selects a side or abstains; the common independent allocator then proposes
between one and five $1 units under each strategy's own $100 bankroll and
the same estimated 95% CVaR ≤ $30 gate. The matched Q-learning comparison
uses the Q policy only for bet/abstain selection and the same allocator. The
legacy `q_learning` metric still reflects Q's learned unit-size action and is
reported separately, not conflated with a matched-selector comparison.
Promotion evidence additionally requires at least 200 unique held-out contests,
200 opportunities, 12 weeks, positive net and week-block lower bound, beating
both matched Q-learning and EV allocation, observed **and** modeled CVaR within
budget, bounded training-posterior uncertainty, and an untouched temporal
holdout. Since current historical scores are revised in place, the existing
`current_revision_backtest` cannot satisfy the untouched-data gate; the
challenger therefore remains `research_only` even if its backtest metrics
improve. Vertex Experiment metrics are named
`heldout/linear_contextual_ts/<metric>` and
`promotion/linear_contextual_ts/<gate>` for the fresh run.

Treat these as research commands, not deployment instructions: a verified
artifact is not automatically promotable, and `BETTING_AGENT_MODEL_PATH` must
not point at research-only output. The current immutable cloud dataset is
`gs://mega-pipeline-l3d-bucket/weekly-risk-agent/datasets/20261111T053040Z-c6712ec0886105cb.json`
(SHA-256 `c6712ec0886105cb98b68f1f7b2b845af4f4457c5b963909af6e5b9dd204b4a6`;
export-query SHA-256
`42e0806ea99d8d0a1e5fa32e22b0aed46350dc494aef70b473ddeca3c6f47e82`).
The pushed training image is
`us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/market-intel@sha256:6b01c08fd827debe82550c0e230694d0f86719e3f861f9849e60cad61389d20f`.
The local research model SHA-256 is
`7a3574bb0cd280b3757b3028b8679c812ab42a8639e5034758d428b90a0bdab5`;
its training-data hash is
`941998e4dd3235bc59c604fc00f3334e79ee5fb5ce15d90ef238a7d5013aff8f`.
The local model did **not** pass its calibration/promotion gates. Its
week-block uncertainty included zero; the observed local Q-learning result
does not support a profitability claim.

These image/model hashes and local evaluation numbers describe the initial
preflight, before subsequent fixes to bankroll accounting and Q-learning's
next-opportunity transition and this multi-unit change. They do not validate the current source revision.
Rebuild the image, retrain, and repeat verification before using any artifact;
the initial artifact remains research-only.

On 2026-11-11, the authorized submitter could read Cloud Quotas: the us-east1
N1/E2 training CPU limit was 42, with 300 concurrent pipeline jobs and 1,000
pipeline tasks allowed. No active CustomJobs or PipelineJobs were listed, but
the allocation usage metric returned no time series, not a measured zero.
Runtime impersonation, dataset hash, storage read/write/delete and Experiment
access were verified. Experiment `weekly-risk-agent-paper-v1` contains
`access-check-9dd4e99fc737`, a **preflight-only** run, not training evidence.
Experiment initialization also created Tensorboard
`projects/473303516748/locations/us-east1/tensorboards/8191731062838132736`.

The explicitly authorized fresh retry at **2026-11-11 07:05:56 UTC** also
failed at submission: the project permission check returned no granted
`cloudbuild.builds.create`, `cloudbuild.builds.get`, or `cloudbuild.builds.list`
permissions for `llm-svc-sa@ac215-l3d-labs.iam.gserviceaccount.com`, and the
us-east1 Cloud Build create request returned HTTP **403 PERMISSION_DENIED**.
The requested tag was
`us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/market-intel:weekly-paper-multiunit-20261111t070556z`;
the current-source archive was 374,632 bytes and its generation-protected
upload was deleted after rejection. The default build service-account lookup
also returned 403, so **no build-worker execution identity can be established**;
this is a submitter/project permission blocker, not an observed worker failure.
The current weekly-agent and training test suites passed **20 tests**.

At that failed attempt there was **no build ID or fresh image digest**, and no
new training evidence. The launcher was not run against the stale image, and
no new pipeline was compiled without a successful fresh digest. Attempt evidence, including
source-file hashes and the actual API responses, is saved in the session's
`files/weekly-rl/build-attempt-20261111T070556Z.json`.
This historical permission blocker was resolved in the verified retry below.
Existing preflight runs are not training evidence; the older image and local
model remain stale and research-only.
No IAM writes, quota changes, migration, or serving deployment were performed.

#### Verified cloud execution — 2026-11-11

Using the same authorized submitter
`llm-svc-sa@ac215-l3d-labs.iam.gserviceaccount.com`, Cloud Build
`0594f449-a096-424d-be65-9345e8d661a7` succeeded. The initial pipeline's training
job `1012869218154053632` then failed with an actual worker traceback:
`weekly_training.py:108` passed an `Experiment` object to `aiplatform.init`,
ending in `TypeError: expected string or bytes-like object, got 'Experiment'`.
The narrow fix passes the existing experiment's **name**, not its object.
Launcher fixes also supply the authorized staging bucket, generate lowercase
Vertex IDs, and report the configured pipeline root without accessing the
SDK's nonexistent `PipelineJob.pipeline_root` property.

The corrected training image was rebuilt successfully as Cloud Build
`a10fb182-784a-484e-8666-d63bec4574dc` (20-minute build timeout), using the
platform-selected build worker `473303516748-compute@developer.gserviceaccount.com`.
Its pinned URI is
`us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/market-intel@sha256:c8a36399840f224d4761094e75d6856968200c7e3d41b6d0ed41284f75760e6a`.
The separately approved small-step pipeline
`weekly-risk-agent-20261111t072931z-a7a7b76f-pipeline` reached
**PIPELINE_STATE_SUCCEEDED**; validate, train, and verify all succeeded.
Its training CustomJob `6372434249701654528` independently reports
**JOB_STATE_SUCCEEDED**. It ran with runtime identity
`market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com`,
seed **42**, and **3,000 episodes**, without a duplicate submission.

The exact standalone CustomJob request remains blocked:
**400 `Machine type "n1-standard-2" is not supported.`**
No larger/different worker was substituted. A different standalone machine
requires separate approval; successful pipeline training is not evidence that
the unsupported standalone request succeeded.

Experiment `weekly-risk-agent-paper-v1` contains the actual training run
`pipeline-20261111t072931z-a7a7b76f-pipeline`, with verified dataset/image
parameters and heldout metrics:

| Strategy | Net profit (paper units) | Maximum drawdown | Observed weekly CVaR95 loss |
| --- | ---: | ---: | ---: |
| Q-learning | -166.740787 | 180.219115 | 41.369034 |
| EV allocator | -272.773291 | 380.034477 | 88.545455 |
| Current benchmark | -52.451400 | 82.416166 | 27.510368 |
| Abstain | 0 | 0 | 0 |

Downloaded artifact hashes were independently verified against pipeline
verification and validation outputs:

- Frozen dataset SHA-256:
  `c6712ec0886105cb98b68f1f7b2b845af4f4457c5b963909af6e5b9dd204b4a6`.
- Model SHA-256:
  `0cb5c771c0fb8dbdbfda0ab18034f2876aa60de91a12ea45eac13b50910aca4b`.
- Training-data SHA-256:
  `b9fd78328e95537a500b16d4a2d8e4bac5941e384b4d4d5ac96a89f6c9d3f27d`.
- Verification artifact SHA-256:
  `325218f484bfd7dbe76c4ae071d46127c7364709aa9469b47d747536a5706af5`.

The model is **research_only**, not promoted. Calibration, positive RL net
profit, and positive week-block lower-confidence-bound gates failed.
Sample-size, estimated weekly CVaR budget, and RL-versus-EV gates passed.
The current-revision backtest contains **32 heldout weeks / 2,555 rows**;
these negative results are not a profitability claim.
Focused training, betting-agent, and launcher regressions passed **35 tests**.
Exact worker logs, terminal job responses, Experiment metrics, and artifact
hashes are preserved in the session's `files/weekly-rl/`, including
`worker-traceback-1012869218154053632.json` and
`verified-execution-20261111t072931z.json`.
No new Tensorboard, IAM write, quota change, production migration, serving
deployment, or commit was performed.

For an eventual **isolated demo service only**, use the pinned image digest and
explicitly approved IAM, verify an authenticated model/status response and
paper-only route behavior, and keep the provider unset. Roll back by routing
that isolated service to its previous immutable image revision and unsetting
`BETTING_AGENT_MODEL_PATH`; leave immutable portfolio/audit records and schema
untouched. No production service replacement, database migration, or deployment
is authorized by this documentation.

```
uv run python scripts/run_weekly_agent_vertex.py \
  --project ac215-l3d-labs \
  --region us-east1 \
  --bucket mega-pipeline-l3d-bucket \
  --credentials-file "$GOOGLE_APPLICATION_CREDENTIALS" \
  --runtime-service-account "market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com" \
  --dataset-uri "$DATASET_URI" \
  --image-uri "$IMAGE_URI" \
  --pipeline-spec "$PIPELINE_SPEC" \
  --seed 42 \
  --episodes 3000 \
  --run both
```

### Authorized rollout attempt — 2026-11-11 18:35 UTC

**Staging was attempted and denied by Cloud Run authorization.** The authorized
submitter `llm-svc-sa@ac215-l3d-labs.iam.gserviceaccount.com` submitted an
image-only `gcloud run services update` using the approved immutable digest
below, `--no-traffic`, and staging tag `weekly-agent-20261111`. The exact failure:

```text
PERMISSION_DENIED: Permission 'run.services.update' denied on resource
'namespaces/ac215-l3d-labs/services/market-intel' (or resource may not exist).
```

No new revision or tag was created, and no traffic shift was attempted.
Production remains **`market-intel-00014-qsh`, 100%**, image
`us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/market-intel:ee2e0b0`
(previously verified digest
`sha256:3efc3ca540c3cfc7725c542cde9d228ee9285fcd77cef4fd8c4c64187a1432c0`).
Service Ready/ConfigurationsReady/RoutesReady conditions remain true.
Post-attempt fingerprints confirm unchanged runtime specification excluding
image, environment/secret references, resources, task URLs, and template/service
annotations; the image also remains unchanged. No IAM or SQL writes occurred.

Fresh checks at `https://market-intel-473303516748.us-east1.run.app` used a
legitimate ID token issued directly from the authorized submitter key, without
impersonation: `/health` **200** (`{"status":"ok"}`), `/` **200**,
`/api/v1/betting-agent/model` **404**, `/api/v1/gameday/games` **401**, and
`/weekly-agent` **404**. The five existing dashboard tabs remain present;
the weekly-agent UI is not deployed. Without IAM authentication, health is
**403**. Existing-production ERROR+ logs over the five-minute query window
returned zero entries. No staged revision exists to validate startup or new routes.

Cloud Run IAM authentication does not establish application-user authentication.
The existing user credential requires interactive reauthentication, has no
cached user ID token, and its earlier ID-token audience did not match the app
client. No authenticated analyst-data success or production inference is claimed.
`BETTING_AGENT_*` remains absent; the default model artifact stays unset.
Q and contextual TS remain research-only; no promotion, training, live wagers,
migration, rebuild, or commit occurred. The previous **123 passed** test result
is retained; only deployment documentation changed.

The administrator's EXECUTE grant and migration 001–009 table checks were
already verified. Preexisting elevated database privileges are a separate
operator concern, **not this rollout's gate**. The actual blocker is the
submitter's denied `run.services.update`; an authorized operator must resolve
that permission or perform the approved rollout. No other identity was used
to bypass the denial. Rollback was unnecessary because production did not change.
Session evidence: `rollout-baseline-20261111.json` and
`rollout-attempt-20261111.json` in `files/weekly-rl/deployment/`.

### Historical deployment attempt — 2026-11-11 18:21 UTC (superseded above)

**Built successfully; deployment blocked before staging or traffic changes.**
Fresh Cloud Build `4c63305c-abc7-4879-af32-5609233e0c33` used the current
dirty working tree (including the weekly paper selector and contextual-TS UI),
`E2_MEDIUM`, and a 1,200-second build timeout. Its verified immutable image is:

```text
us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/market-intel@sha256:2807fb4e787a6c5eb5f7752bf6dd4d7de6dad192ced82c90b60af7ffd9b8beb7
```

The focused betting-agent, weekly-agent/training/Vertex, Gameplan, Gameday,
dashboard, and API regression suites passed: **123 passed**, exit code 0.
Read-only production catalog checks, authenticated as the impersonated runtime
database role, found all migration 001–009 tables, including all four
`betting_agent_*` tables, with runtime table privileges and required view access.
However, the runtime lacks `EXECUTE` on
`market_intel.gameplan_lock_sources()`, which Gameplan saving actually calls.
An authorized database administrator must review and execute, in `bettor_db`:

```sql
GRANT EXECUTE ON FUNCTION market_intel.gameplan_lock_sources()
TO "market-intel-runtime-648@ac215-l3d-labs.iam";
```

No SQL migration, grant, IAM, environment, secret, resource, or traffic changes
were applied. Do not shift traffic until this prerequisite has been rechecked,
then stage the immutable image with no traffic and verify that revision.
No new revision was created; production remains
`market-intel-00014-qsh` at **100%**, image digest
`sha256:3efc3ca540c3cfc7725c542cde9d228ee9285fcd77cef4fd8c4c64187a1432c0`.
The existing service retains its runtime service account, 1 CPU / 512 MiB,
environment, IAM-only access, and other settings.

Baseline checks at
`https://market-intel-473303516748.us-east1.run.app` used a legitimate
runtime-service-account Cloud Run IAM OIDC token in
`X-Serverless-Authorization`: `/health`, `/api/v1/config`, and `/` returned 200;
the dashboard contains Gamechat, Gameday, Gameplan, Gamehut, and Gameadmin.
Missing application login returned 401, not 500, for Gameday, Gameplan,
Gamehut, and pipeline APIs; an invalid application bearer also returned 401.
The **old revision** returns 404 for `/api/v1/betting-agent/model`, so the new
weekly feature is **not deployed**. Without Cloud Run IAM credentials,
`/health` returns the expected infrastructure 403.

The existing user ID token has the wrong audience for this application's
Google sign-in client. No authenticated analyst-data success or browser login
is claimed; service-account IAM tokens do not substitute for an allowlisted
Google user login. No new-revision startup/model logs exist because staging was
blocked. The current service has no `BETTING_AGENT_*` model environment, and
the new source's model loader returns `blocked` with
`BETTING_AGENT_MODEL_PATH is unset; paper recommendations abstain.`
Both Q and contextual TS remain research-only; no artifact was promoted,
no training was run, and real wagering remains disabled.

Rollback command for a later deployment, if needed (not executed here):

```bash
gcloud run services update-traffic market-intel \
  --project ac215-l3d-labs --region us-east1 \
  --to-revisions market-intel-00014-qsh=100
```

Verified JSON evidence and the build-source hash manifest are under the
requested session artifact directory `files/weekly-rl/deployment/`.

### Contextual Thompson-sampling comparison — 2026-11-11

The approved fresh Cloud Build `3580b46b-c4c2-4b2f-a14b-b613d123d30a`
succeeded. The bounded Vertex pipeline
`weekly-risk-agent-pipeline-20261111t174757z-5323a2f0-pipeline` reached
`PIPELINE_STATE_SUCCEEDED`; its `weekly-risk-agent-paper-v1` Experiment run
`pipeline-20261111t174757z-5323a2f0-pipeline` is `COMPLETE`. No standalone
CustomJob was submitted. The pipeline used the current-revision dataset
`gs://mega-pipeline-l3d-bucket/weekly-risk-agent/datasets/20261111T053040Z-c6712ec0886105cb.json`.

The immutable image is
`us-east1-docker.pkg.dev/ac215-l3d-labs/market-intel/market-intel@sha256:71287004ee3ff85bb6fd231eefbc642f5d8517d69fcb7317f61bc122aec82dd9`.
The verified model SHA-256 is
`3e30e32d91a7eb62b3b02718e2870780aa428fdc0f4f97dd9903f219af9f02dc`,
the training-data SHA-256 is
`36b1b3a28356b477fdf75035f0f2587e70da396235f110c5b8c40984c8d5f075`,
and the source-dataset SHA-256 is
`c6712ec0886105cb98b68f1f7b2b845af4f4457c5b963909af6e5b9dd204b4a6`.
An independent local verification of the downloaded artifact reproduced its
model and source-dataset hashes and confirmed its `research_only` status.

The heldout slice contains 32 weeks, 1,335 canonical contests, and 2,555 quote
rows. The contextual TS, matched Q selector, EV selector, and current benchmark
share the quote opportunities, contest outcomes, independent $100 bankroll,
1–5 unit allocator, and modeled $30 weekly CVaR95 limit. The legacy Q-learning
row retains its learned sizing and is reported separately.

| Strategy | Net paper P&L | Modeled CVaR95 loss | Observed weekly CVaR95 loss | Week-block 95% lower bound |
| --- | ---: | ---: | ---: | ---: |
| Linear contextual TS | -$87.33 | $30.00 | $45.71 | -$11.50 |
| Matched Q selector | -$146.97 | $29.98 | $48.00 | -$12.66 |
| EV allocator | -$272.77 | $29.96 | $88.55 | -$23.34 |
| Current benchmark | $36.51 | $29.98 | $40.73 | -$5.09 |
| Legacy Q-learning (learned sizing) | -$166.74 | $29.99 | $41.37 | -$11.24 |

The training posterior reward standard deviation was 0.0801 on average and
0.3532 at maximum; its training-risk uncertainty gate passed. TS beat both
matched selectors in this backtest, but its net P&L was negative, observed
CVaR95 exceeded the $30 limit, its week-block lower bound was negative,
calibration failed, and the data-vintage gate confirmed there is no untouched
temporal test set. The artifact therefore remains **research-only**; these
historical comparisons are not evidence of future profitability and do not
authorize promotion, live exploration, or wager execution. The detailed
pipeline and Experiment evidence is retained in the session artifacts under
`files/weekly-rl/bandit/`.

```
bash scripts/deploy-model.sh \
  --model-uri "gs://BUCKET/PATH/model.json" \
  --sha256 "EXPECTED_SHA256" \
  --strategy linear_contextual_ts \
  --mode research
```