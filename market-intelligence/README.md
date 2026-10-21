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
