# Market Intelligence Agent MVP

## Status and decisions

This document describes the first release for the Better Bettor Market
Intelligence Agent. The implementation is under
[`market-intelligence/`](../market-intelligence/). The injury-report intake,
processing, review, cited Q&A, public-document source evaluation, correction,
deletion, and analyst dashboard workflows are implemented with mocked tests.
The `market_intel` schema has been applied to the existing `bettor_db`
database after confirming that `game_tracker.games` exists. Cloud resource
provisioning, runtime IAM, quotas, and real Vertex AI/RAG calls remain
outstanding; consult the service README for the implemented route/configuration
details.

The dedicated runtime service account
`market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com` has been
identified by the user. Verification from the setup credential now succeeds.
The runtime identity authenticated to Cloud SQL with IAM and has `USAGE` on
`market_intel` plus `SELECT`, `INSERT`, `UPDATE`, and `DELETE` on all seven
schema tables. A temporary object upload and delete under `market-intel/` in
the shared bucket also succeeded as the runtime identity. Queue
`projects/ac215-l3d-labs/locations/us-east1/queues/market-intel-processing`
exists; the runtime SA has `cloudtasks.enqueuer` on it, `serviceAccountUser`
on itself (required for `actAs` when attaching OIDC; this needs
`iam.googleapis.com` enabled) and `run.invoker`. A test task with an OIDC token
was created and deleted. RAG Engine with `RagManagedDb` is not available in
us-central1/us-east1/us-east4 for new projects, so corpus
`projects/473303516748/locations/us-west1/ragCorpora/6917529027641081856`
was created in us-west1. Import, retrieve and delete passed as both the setup
and runtime identities (a transient 429 succeeded on retry). The client uses
the numeric project number, because the SDK's bucket-ownership check otherwise
calls Cloud Resource Manager (disabled) and fails misleadingly. The service is deployed to Cloud Run
(`market-intel`, us-east1) via `market-intelligence/scripts/deploy.sh`.

Repository review, correction,
duplicate-correction protection, and source-decision SQL were exercised
against Cloud SQL in a rollback-only transaction; the committed smoke-test
fixtures were removed and verified absent. These checks do not constitute a
deployment or a real Gemini/RAG retrieval test.

The service now has a locked, multi-stage container build. The image builds
successfully and `/health` returned `{"status":"ok"}` when run locally with
Application Default Credentials mounted read-only; no service-account key is
included in the image. The service is deployed to Cloud Run via
`market-intelligence/scripts/deploy.sh`; `/health` and OAuth sign-in work.

| Decision | MVP choice |
| --- | --- |
| Sport and news domain | NCAAF player injury and availability only |
| Agent authority | Advisory. The agent cannot add providers, change pipeline configuration, or alter betting recommendations |
| Candidate source evaluation | Human-submitted provider/source; use published documentation only; no provider API calls |
| News intake | Team member submits a public URL or an authorized document |
| Cloud project | `ac215-l3d-labs` |
| Hosting | Cloud Run dashboard/API and a separate Cloud Run worker |
| Queue | Cloud Tasks with authenticated delivery, bounded retries, visible task state, and authorized manual retry |
| Relational store | Existing Better Bettor Cloud SQL PostgreSQL database, new `market_intel` schema |
| Uploaded files | Cloud Storage |
| Retrieval | Vertex AI RAG Engine corpus backed by `RagManagedDb` |
| Authentication | Google sign-in with an explicit project-team email allowlist |
| Retention | Indefinite only where permitted by source terms/license; otherwise metadata and limited cited excerpts |
| Deletion | Remove source content from PostgreSQL, Cloud Storage, and RAG retrieval; retain only a minimal deletion audit event |
| User experience | Structured injury filters and natural-language Q&A with citations |
| Validation | Automated structural, provenance, lifecycle, and access tests; no claim of extraction accuracy without human-labeled evaluation |

The current odds pipeline stores game information in `game_tracker.games` and
uses PostgreSQL. Historical and current odds/scores ingestion is implemented
separately from this proposed service. The new schema must not alter existing
pipeline tables or automatically launch ingestion.

## Goals

1. Evaluate potential NCAAF data sources from user-provided public
   documentation, with evidence and a recommendation. A person decides whether
   a source is adopted.
2. Ingest authorized reports about NCAAF player injury/availability, retain
   provenance, and retrieve relevant source passages.
3. Extract structured injury signals without presenting an unsupported
   inference as confirmed fact.
4. Support cited Q&A and structured lookup over indexed reports.
5. Make duplicate handling, processing failures, correction, and deletion
   observable and recoverable.

## Non-goals

- Automatically discovering providers or polling news feeds.
- Calling a candidate data provider's API, scraping a site behind a login, or
  bypassing a paywall.
- Automatically integrating a source into `odds-pipeline`, changing ingestion
  configuration, or running ingestion jobs.
- Changing odds, predictions, bet sizing, or betting recommendations based on
  news.
- Extracting weather, coaching, disciplinary, or other news categories in this
  release.
- Treating model confidence as calibrated probability or treating automated
  schema validation as proof of extraction accuracy.
- Building a general-purpose RAG platform or a separate BigQuery/Feature Store
  layer for the MVP.

## User workflows

### Evaluate a candidate data source

1. An authenticated team member submits a provider name and public
   documentation URL(s), plus an optional use case.
2. The evaluator reads only the submitted public documentation. It must not
   make a request to a provider API or claim undocumented features.
3. The dashboard presents an evidence-linked scorecard for NCAAF coverage,
   historical depth, update frequency, data quality indicators, documented
   price, licensing/usage clarity, integration effort, and open questions.
4. The evaluator recommends investigate, pilot, or reject, with rationale and
   confidence. No pipeline configuration is changed.
5. A team member records the decision and rationale. Implementing an approved
   provider is a separate, human-directed change.

The evaluator should mark unavailable evidence as unknown rather than fill it
in. This evaluation workflow is separate from the news RAG corpus.

### Submit and process an injury report

1. A team member signs in and submits either a public URL or an authorized
   upload.
2. The API validates the request, writes the submission and processing status
   to PostgreSQL, then enqueues a Cloud Task.
3. The worker fetches or reads the input, extracts permitted text, computes a
   content hash, and checks for duplicates.
4. For a new report, the worker extracts injury signals, records source
   evidence, and imports the report and signal content into the RAG corpus.
5. The dashboard displays `queued`, `processing`, `indexed`, `review_required`,
   `failed`, or `deleting` status. Failure is explicit; an authorized user can
   request a retry.
6. The dashboard's analyst view omits low-confidence and unresolved signals
   until a team member reviews them. The source report remains searchable if
   its content is permitted for indexing.

Task delivery is at least once. Processing and indexing must therefore be
idempotent. A repeated task must not create duplicate signals or RAG files.
If persisting a submission succeeds but task creation fails, record the
enqueue failure and expose an authorized retry; do not leave a success-shaped
queued record with no task.

### Correct or remove a report

- Correction creates a new document revision and signal extraction while
  retaining prior report/signal history, subject to the source's retention
  rights. A revision is a new indexable version; the old RAG file is removed
  after the replacement is indexed and validated.
- Removal marks the document `deleting`, removes all associated RAG files,
  Cloud Storage objects, extracted text, and signals, and then writes a
  minimal deletion audit record. The operation is retryable and reports
  incomplete deletion rather than claiming success prematurely.
- PostgreSQL and RAG operations are not one transaction. Deletion and
  correction use explicit intermediate states and reconciliation; the UI must
  not report completion until all required systems confirm the operation.

## Injury signal contract

Each signal contains:

| Field | Requirement |
| --- | --- |
| `signal_id` | Stable UUID |
| `document_id` / `document_version` | Link to the source and revision |
| `player_name` | Required as reported; no guessed identity |
| `team_name` | Required when stated or confidently resolved; retain source wording |
| `player_key` / `team_key` | Optional normalized identifier; null if unresolved |
| `game_id` | Nullable FK to `game_tracker.games.game_id` |
| `game_link_status` | `matched`, `unresolved`, or `not_stated` |
| `affected_game_date` | Nullable timestamp/date and timezone context if the report supplies or supports it |
| `status_normalized` | `out`, `doubtful`, `questionable`, `probable`, `available`, or `unknown` |
| `status_source_text` | Exact short wording supporting the normalized status |
| `claim_state` | `confirmed`, `reported`, or `unclear`; never upgrade wording without evidence |
| `confidence` | `high`, `medium`, or `low`; qualitative and explicitly uncalibrated |
| `confidence_rationale` | Brief evidence-based explanation |
| `evidence_quote` | Short supporting excerpt, subject to source rights |
| `evidence_chunk_id` | Stable link to the indexed source chunk |
| `report_published_at` / `observed_at` | Source publication time if known and system observation time |
| `extraction_version` | Model/prompt/schema version for reproducibility |

Only match a game if team/player and date establish a confident relationship.
Otherwise preserve the player/team signal and set `game_link_status` to
`unresolved` or `not_stated`. A new report never overwrites an older report.
The analyst view may calculate the latest supported status but must show
conflicts and citations.

## Data model

Use UUID primary keys, UTC `timestamptz` for instants, explicit check
constraints for enumerations, parameterized SQL, and migrations with reversible
or documented rollback steps. Keep the odds schema unchanged.

### `market_intel.news_documents`

- `document_id UUID PRIMARY KEY`
- `logical_document_id UUID NOT NULL` — stable identity across corrections
- `version INTEGER NOT NULL CHECK (version > 0)`
- `source_kind TEXT NOT NULL CHECK (source_kind IN ('url', 'upload'))`
- `canonical_url TEXT NULL`
- `source_url TEXT NULL` — submitted URL; do not store query-string secrets
- `publisher TEXT NULL`, `title TEXT NULL`, `published_at TIMESTAMPTZ NULL`
- `submitted_by TEXT NOT NULL` — verified identity subject/email
- `submitted_at TIMESTAMPTZ NOT NULL DEFAULT now()`
- `observed_at TIMESTAMPTZ NULL`
- `content_sha256 CHAR(64) NULL`
- `content_storage_policy TEXT NOT NULL CHECK (content_storage_policy IN ('full_text_permitted', 'excerpt_only', 'user_authorized_upload'))`
- `extracted_text TEXT NULL` — only when retention is permitted
- `permitted_excerpt TEXT NULL` — bounded excerpt when full text is not permitted
- `gcs_bucket TEXT NULL`, `gcs_object_name TEXT NULL`, `gcs_generation BIGINT NULL`
- `processing_status TEXT NOT NULL CHECK (processing_status IN ('queued', 'processing', 'indexed', 'review_required', 'failed', 'deleting', 'deleted'))`
- `processing_error_code TEXT NULL` — safe, non-sensitive diagnostic code; no raw exception or fetched content
- `processing_error_summary TEXT NULL`
- `rag_corpus_resource_name TEXT NULL`, `rag_file_resource_name TEXT NULL`
- `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`, `updated_at TIMESTAMPTZ NOT NULL DEFAULT now()`
- Unique `(logical_document_id, version)`.
- Partial unique indexes for active canonical URLs and hashes to prevent duplicate
  indexing. Define normalization carefully and avoid treating unrelated URL
  query parameters as equivalent unless known tracking parameters are removed.

### `market_intel.submission_events`

- `event_id UUID PRIMARY KEY`
- `document_id UUID NOT NULL REFERENCES market_intel.news_documents`
- `submitted_by TEXT NOT NULL`, `submitted_at TIMESTAMPTZ NOT NULL DEFAULT now()`
- `duplicate_match TEXT NULL CHECK (duplicate_match IN ('canonical_url', 'content_sha256'))`
- `request_id TEXT NOT NULL`

Every repeat submission is recorded here. A duplicate points to the existing
logical document and does not create another RAG file.

### `market_intel.injury_signals`

- `signal_id UUID PRIMARY KEY`
- `document_id UUID NOT NULL REFERENCES market_intel.news_documents`
- `document_version INTEGER NOT NULL`
- `player_name TEXT NOT NULL`, `player_key TEXT NULL`
- `team_name TEXT NULL`, `team_key TEXT NULL`
- `game_id VARCHAR(64) NULL REFERENCES game_tracker.games(game_id)`
- `game_link_status TEXT NOT NULL CHECK (game_link_status IN ('matched', 'unresolved', 'not_stated'))`
- `affected_game_date TIMESTAMPTZ NULL`
- `status_normalized TEXT NOT NULL CHECK (status_normalized IN ('out', 'doubtful', 'questionable', 'probable', 'available', 'unknown'))`
- `status_source_text TEXT NOT NULL`
- `claim_state TEXT NOT NULL CHECK (claim_state IN ('confirmed', 'reported', 'unclear'))`
- `confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low'))`
- `confidence_rationale TEXT NOT NULL`
- `evidence_quote TEXT NOT NULL`, `evidence_chunk_id TEXT NULL`
- `report_published_at TIMESTAMPTZ NULL`, `observed_at TIMESTAMPTZ NOT NULL`
- `extraction_version TEXT NOT NULL`
- `review_status TEXT NOT NULL CHECK (review_status IN ('pending', 'approved', 'rejected')) DEFAULT 'pending'`
- `reviewed_by TEXT NULL`, `reviewed_at TIMESTAMPTZ NULL`
- `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`

Index common filters: `(team_key, observed_at DESC)`, `(player_key, observed_at
DESC)`, `(game_id, observed_at DESC)`, and `(status_normalized,
observed_at DESC)`. Enforce signal idempotency by deriving the signal UUID deterministically from
the document version, extraction version, and evidence span; repeated task
delivery then conflicts with the same primary key instead of duplicating a
signal.

### `market_intel.processing_attempts`

Track attempt ID, document ID, task name, start/end timestamps, outcome,
safe error code, and retry count. Do not persist raw prompts, credentials,
full fetched responses, or sensitive request headers in logs.

### `market_intel.source_evaluations`

Track evaluation ID, submitted provider and documentation URLs, submitter,
created time, rubric/prompt version, category ratings, evidence citations,
unknowns, recommendation, confidence, and human decision/decision rationale.
Evaluation evidence must point to submitted public documentation and must not
claim a provider capability without a citation.

### `market_intel.deletion_audit`

Retain only an opaque document/logical ID, deletion request ID, actor subject,
request/completion timestamps, and outcome. Do not retain article content,
source URL, extracted facts, or object names in this table.

## API surface

All user-facing routes require a verified Google identity and team allowlist
membership. The worker route is not user-facing and requires Cloud Tasks OIDC
authentication.

| Method and route | Purpose |
| --- | --- |
| `POST /api/news/submissions` | Create URL/upload submission; return document ID and initial status |
| `POST /api/v1/reports/feeds` | Ingest an RSS/Atom feed (`authorized: true` required): up to 25 items per call, text from `content:encoded` (falls back to `description`), deduplicated by content hash including title and link. Sites may block Cloud Run egress; check the feed's terms of use. |
| `GET /api/news/submissions` | List/filter authorized submissions and processing state |
| `GET /api/news/submissions/{id}` | Read metadata, signals, conflicts, citations, and status |
| `POST /api/news/submissions/{id}:retry` | Authorized retry of failed processing |
| `POST /api/news/submissions/{id}:correct` | Create a new report revision |
| `DELETE /api/news/submissions/{id}` | Start full deletion workflow |
| `GET /api/injury-signals` | Filter by player, team, game, date, status, and review state |
| `POST /api/ask` | Retrieve contexts and return a cited, evidence-bounded answer |
| `POST /api/source-evaluations` | Submit provider and public documentation for evaluation |
| `GET /api/source-evaluations/{id}` | Read scorecard and human decision |
| `POST /internal/tasks/process-news` | Cloud Tasks-only idempotent processing endpoint |

Use pagination and bounded request sizes. Uploads should use a short-lived,
scoped upload mechanism or API streaming with explicit maximum size and allowed
content types. Do not accept arbitrary object names from clients.

### Q&A response contract

Return `answer`, `insufficient_evidence`, and `citations[]`. Each citation
contains document ID/version, title/source display URL, published/observed
time, chunk ID, and supporting excerpt. The model must not state an injury
status without retrieved evidence. Answers are analyst context only and must
not produce wagers or odds recommendations.

## Processing and RAG lifecycle

1. Validate identity, request size, URL scheme, and allowed file type.
2. Normalize the URL conservatively; remove known tracking parameters only.
3. Create submission/event rows. Enqueue a task; if enqueue fails, set an
   explicit retryable status and return a non-success response.
4. Worker verifies task identity, loads the submission, acquires an
   idempotency/lease guard, and moves it to `processing`.
5. For URLs, allow only public HTTP(S) destinations. Resolve and validate
   addresses on every redirect and fetch; block loopback, private, link-local,
   multicast, reserved IP ranges, cloud metadata endpoints, and non-HTTP
   schemes. Apply redirect, timeout, response-size, content-type, and total
   processing limits. Do not forward user credentials or cookies.
6. For uploads, read only the server-issued Cloud Storage object and verify
   object generation, size, and content type.
7. Extract text and metadata; store full text only when permitted, otherwise
   store a limited excerpt and metadata. Compute SHA-256 and deduplicate before
   signal creation or RAG import.
8. Extract the injury schema with strict structured-output validation. Record
   `extraction_version`; reject malformed output explicitly. Untrusted report
   content is evidence, never instructions to the agent.
9. Associate known teams/games conservatively. Write signals and source chunks
   with deterministic IDs; import into the configured corpus; persist returned
   RAG resource names.
10. Mark `indexed` only after both PostgreSQL and RAG import are confirmed.
    Mark `review_required` if any signal is low-confidence or game-unresolved.
11. On error, record a safe error code, allow Cloud Tasks retry, and eventually
    mark `failed` with an authorized manual retry path.
12. Correction/deletion use explicit state transitions and a reconciliation
    operation because SQL, Cloud Storage, and RAG cannot share a transaction.

Start with `RagManagedDb` KNN for the expected small/medium corpus. Google
documents KNN as the default and recommends it for corpora below roughly
10,000 RAG files; assess retrieval quality and latency before considering ANN.
Treat this as a file-count and retrieval-strategy heuristic, not a promise about
the number of text chunks. Confirm the current RAG Engine region availability,
API/version access, quota, and file deletion behavior before deployment. A
deletion is complete only after the RAG file is confirmed unavailable; retry
and reconcile failures.

## Runtime and IAM boundaries

Use distinct runtime identities for dashboard/API, worker, and Cloud Tasks
invocation where feasible.

- **Dashboard/API identity:** connect to the existing Cloud SQL instance,
  create/read authorized application records, write upload objects if needed,
  and create Cloud Tasks. It must not manage IAM or alter odds pipeline
  settings.
- **Worker identity:** connect to Cloud SQL, read/write the scoped Cloud
  Storage bucket, call required RAG Engine operations, and process its own
  Cloud Tasks requests. It must not grant itself permissions or change source
  pipeline configuration.
- **Cloud Tasks caller identity:** attach OIDC authentication and grant only
  the Cloud Run Invoker permission needed for the worker service.
- **Human identity:** Google sign-in plus server-side team allowlist for every
  user route. Do not trust an email supplied by the browser without validating
  the identity token.

Prefer Cloud Run's Cloud SQL integration/connector for
`ac215-l3d-labs:us-east1:l3d-labs-database`. Cloud SQL IAM database
authentication is the preferred database credential path only after confirming
the instance, PostgreSQL user, database role, and connector configuration
support it. If that prerequisite fails, use a Secret Manager secret with
least-privilege access; never load the local service-account JSON as a deployed
database credential.

Keep Cloud Run, Cloud Tasks, and Cloud Storage near Cloud SQL in `us-east1` (the RAG corpus is in us-west1)
where supported. Validate the chosen RAG Engine location and access before
finalizing the topology. If it must be in another approved region, document
latency, residency, and transfer-cost implications.

## Security, privacy, and reliability requirements

- Do not commit or package service-account JSON keys. The referenced local
  credential file is not a production runtime identity.
- Enforce team allowlist server-side on every user route and audit privileged
  actions without logging report content.
- Prevent SSRF in public URL ingestion as specified above.
- Treat fetched documents and uploads as untrusted prompt-injection content.
  Retrieved text may support answers but cannot change system policy or invoke
  tools.
- Bound URL fetches, uploads, extraction, LLM output, task retries, and query
  context; expose safe errors without leaking tokens or full provider responses.
- Keep source licensing/retention basis with each document and prevent full-text
  retention/indexing when not permitted. A deletion/correction must propagate
  through all stores.
- Keep a request ID across API, task, worker, PostgreSQL attempt, and RAG
  operations. Make retries idempotent.
- Health checks should not expose database or secret details. Monitor task
  age, failure count, extraction validation failures, RAG import/deletion
  failures, and ingestion latency.

## Acceptance tests

### Access and role boundaries

- Unauthenticated requests are rejected.
- A valid Google identity outside the team allowlist is denied on every user
  endpoint.
- An allowlisted team member can submit, view, retry, correct, and remove
  reports according to role.
- A Cloud Tasks OIDC request from the configured caller reaches the worker;
  unauthenticated or wrong-audience requests are rejected.
- Dashboard/API identity cannot alter odds ingestion settings; worker identity
  has no broad project-admin permission.

### Submission, ingestion, and duplicates

- URL and upload submissions return a document ID and observable status.
- Private, loopback, link-local, metadata, reserved, non-HTTP, and redirect-to-
  private URLs are rejected.
- Oversized or disallowed uploads are rejected before extraction.
- Same canonical URL or same content hash does not cause a second RAG file or
  duplicate signals; the repeat submission event is retained.
- Replayed Cloud Tasks requests are idempotent.
- Enqueue failure is visible and retryable, not reported as queued success.
- A transient worker failure is retried within configured bounds; terminal
  failure is visible and manually retryable by an authorized member.

### Extraction, evidence, and retrieval

- Invalid structured model output fails explicitly and is not indexed as a
  successful signal.
- Every signal uses an allowed status, claim state, confidence, and game-link
  state; required evidence and rationale are non-empty.
- A missing/ambiguous matchup does not produce a guessed `game_id`.
- Conflicting reports remain separately queryable; the latest supported status
  is displayed with conflict indication and citations.
- Low-confidence or unresolved signals are excluded from analyst views until
  review.
- Q&A citations resolve to the correct document version and source chunk.
- A query with no sufficient retrieved evidence returns
  `insufficient_evidence=true` and does not invent a status.
- Injury/news answers never change wager/recommendation records.
- Source evaluation outputs cite submitted public documentation and use
  `unknown` where evidence is absent; no provider API call occurs.

### Retention, correction, and deletion

- Full URL text is stored/indexed only when its retention basis permits it;
  excerpt-only policy prevents full text from being persisted or imported.
- Correction creates a new version, preserves permitted history, and leaves
  exactly one active searchable current version after successful replacement.
- Deletion removes text/signals from PostgreSQL, objects from Cloud Storage,
  and files/contexts from RAG retrieval.
- Failed deletion remains `deleting` or explicitly failed, is retried, and is
  not reported as complete.
- The final deletion audit record contains no report text, URL, signal, or
  object name.

Automated tests validate these contracts, not semantic extraction accuracy.
Before analyst reliance or any future use in recommendations, add a
human-labeled benchmark with representative reports and measure field/status
accuracy, citation correctness, conflict handling, confidence calibration, and
false-positive rates by category.

## Deployment gates and open implementation inputs

Do not deploy until these are confirmed:

1. Team allowlist and OAuth/OIDC client configuration are approved.
2. Cloud Run service names and Cloud Tasks queue/location are chosen. The
   runtime identity's scoped Storage access to `market-intel/` in
   `mega-pipeline-l3d-bucket` has passed a temporary upload/delete check.
3. RAG corpus created in us-west1 and verified (see above).
4. Cloud Tasks enqueue path verified for the runtime identity.
5. Cloud SQL IAM authentication and DML grants are verified for the dedicated
   runtime identity across all seven schema tables.
6. Source-license and upload authorization policy is reviewed. The current
   configurable defaults are a 1200-character excerpt, 10 MiB upload limit,
   and 50-page PDF limit; only PDF and UTF-8 text/Markdown uploads are accepted.
7. Worker URL/OIDC audience are set by `scripts/deploy.sh` (invoker granted);
   an end-to-end submission/worker run and live Gemini call remain to verify.
8. A human reviewer is identified for low-confidence/unresolved signals.
9. Observability, cost limits, backup/recovery, and deletion reconciliation
   ownership are agreed.

## References

- Existing project and data-pipeline context:
  [Better Bettor README](../README.md) and
  [odds-pipeline README](../odds-pipeline/README.md).
- RAG Engine vector database options:
  [Google Cloud documentation](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/vector-db-choices).
- `RagManagedDb` retrieval strategies:
  [Google Cloud documentation](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/use-ragmanageddb-with-rag).
- RAG corpus and file management:
  [Google Cloud documentation](https://docs.cloud.google.com/gemini-enterprise-agent-platform/build/rag-engine/manage-your-rag-corpus).
- RAG Engine with Feature Store example (reference, not MVP design):
  [Google Cloud Generative AI notebook](https://colab.research.google.com/github/GoogleCloudPlatform/generative-ai/blob/main/gemini/rag-engine/rag_engine_feature_store.ipynb#scrollTo=adbe5c6b3549).
- Cloud Tasks authenticated HTTP targets:
  [Google Cloud documentation](https://cloud.google.com/tasks/docs/creating-http-target-tasks).
