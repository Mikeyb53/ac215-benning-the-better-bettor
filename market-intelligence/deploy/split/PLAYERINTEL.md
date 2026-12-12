# Playerintel

Playerintel is the fifth independently running MI application service, alongside
core, Gametime, Gameplan, and Gamehut. It lists public college football injury
and availability reports from `https://collegefootballnews.com/feed`.

## Public interface

- `/playerintel` in the [CFB React app](../../../cfb-predictor/frontend/README.md#public-playerintel):
  public page with player/team/status
  filters, source links, evidence snippets, warning labels, paging, empty/error
  states, and retry. Open it at
  `http://localhost:3000/playerintel` in frontend development. It is a shared
  navigation tab using Gametime's actual React/Tailwind shell, theme and components.
  All report caveats are in numbered footnotes below the results.
- `GET /playerintel` on the MI service is now a compatibility redirect. Set
  `PLAYERINTEL_FRONTEND_URL` to the React page's absolute HTTP(S) URL. Missing or
  invalid configuration returns an explicit 503; no standalone HTML app is
  packaged. The JSON API is unaffected by redirect configuration.
- `GET /api/v1/playerintel/injuries`: JSON listing, no sign-in required.
  Optional `player` and `team` text filters are limited to 100 characters.
  `status` accepts `out`, `doubtful`, `questionable`, `probable`, `available`,
  or `unknown`. Default `limit=25`, maximum 100; `offset` is bounded to 10,000.
  Response fields include `items`, `has_more`, `limit`, `offset`, `notice`,
  `source`, and the intended UTC `schedule`.
- Each item includes player/team, normalized status, claim state, confidence,
  optional affected-game date, observed time, a source URL/title, an evidence
  snippet of at most 240 characters, `approval=automatic`, policy version, and
  warnings. Observed time is **not** the article's publication time.
- `/health` is liveness; `/ready` checks the database and readability of the new
  tables. An uninstalled migration returns 503, not an empty success.
- There is no public ingestion or mutation endpoint. Analyst/subscriber routes
  and task routes are not registered in this profile. The default monolith is
  unchanged and does not expose Playerintel.

## Feed and approval policy

The job fetches the fixed feed using the existing bounded, public-HTTPS/SSRF
checks and RSS/Atom parser. Only canonical article links on
`collegefootballnews.com` or `www.collegefootballnews.com` are eligible. It uses
the feed item's content or summary, not additional scraping of full articles.
All parseable eligible entries are considered, including stories that produce
zero injury signals. A feed with more than 100 entries fails explicitly rather
than silently dropping a backlog.

The existing Gemini structured extractor still requires verbatim evidence and
supported status values. Fabricated evidence or invalid model output fails the
item; automatic approval does not bypass those checks. Every valid extracted
claim is automatically approved, including low-confidence and unresolved-game
claims, **for Playerintel publication only**. Low confidence, unconfirmed
claims, unresolved games, contradictory reports, unknown publication times,
and observations older than seven days are labeled.

Contradictory status warnings compare approved reports for the same normalized
player and known team, the same stated game date (or both dates absent), and
observations within seven days of each other. This is a conservative warning
heuristic, not identity reconciliation or proof that either report is false.
Older reports remain visible with stale labels. Reports are not a complete
roster or guaranteed current injury status.

No manually reviewed `injury_signals` are modified. Auto-approved news does not
silently become a reviewed Gameday/forecast input. Optional askDilzafer indexing sends
only the structured claim and bounded evidence snippet to a **separate PlayerIntel
RAG corpus**, never the analyst corpus.
Only metadata, a content fingerprint, bounded evidence snippets, and structured
claims are stored; full feed text is transient. Confirm the publisher's terms
and permission to process and display snippets before enabling ingestion.

## Storage, retry, and concurrency

Manual migration [011_playerintel.sql](../../../Sql/market_intel/011_playerintel.sql)
creates `market_intel.playerintel_articles` and
`market_intel.playerintel_signals`. It depends on the existing `market_intel`
schema. It does not backfill data, change existing tables, or grant IAM/database
permissions.

The canonical URL and SHA-256 fingerprint of title/content make unchanged
completed entries idempotent. Changed feed content is re-extracted. Per-article
claims have a 30-minute lease and unique fencing token; the model call happens
outside a database transaction. A successful update atomically replaces that
article's signals. Failed attempts can be retried; superseded workers cannot
publish over a newer claim. While refreshing or after a failure, that article
is excluded from the public listing until completion. Partial batch failures
are counted, logged without source/model/credential contents, and cause a
nonzero job exit. Previously completed unchanged items are skipped on retry.

The first run considers the feed's current window only. There is no historical
crawl or guarantee that articles dropped from the feed between polls are seen.
There is no public moderation endpoint. A database operator can reject a
published signal; refreshing changed source content replaces that article's
signals under the automatic policy.

## Local setup and six-hour schedule

1. Obtain DBA approval to apply migration 011 to the **development clone**
   (`ac215-l3d-labs:us-east1:l3d-labs-database-dev`, database `bettor_db`).
   Do not run disposable PostgreSQL test suites against that clone.
2. Grant the public reader SELECT on the two Playerintel tables and USAGE on
   `market_intel`. The ingestion identity needs SELECT/INSERT/UPDATE on
   `playerintel_articles` and SELECT/INSERT/DELETE on `playerintel_signals`.
   Both need Cloud SQL connectivity and IAM database login. The job also needs
   Vertex AI permission and outbound feed access. Use separate reader/writer
   identities for deployment.
3. Configure the normal [Compose environment](README.md) with the development
   database and ADC. Public-only reads need no OAuth, Gemini, RAG, bucket, or queue
   settings; optional askDilzafer requires the configuration below. The job additionally needs `GOOGLE_CLOUD_PROJECT`,
   `GOOGLE_CLOUD_REGION`, and `GEMINI_MODEL`. Core retains its existing settings.
   Configure the CFB orchestrator's `PLAYERINTEL_API_URL` to this service or
   the split gateway base URL. Its fixed public GET proxy supplies the React
   page without subscriber login; do not point it at the default MI monolith.
   Set `PLAYERINTEL_FRONTEND_URL` on the reader for the compatibility redirect.
4. Build/start the split stack normally. After migration/grants, check the
   Playerintel reader's `/ready` inside its container.
5. After confirming feed permission and approving development writes/model
   charges, manually run one ingestion:

   ```bash
   docker compose --profile ingestion run --rm playerintel-ingest
   ```

   This is opt-in; regular `docker compose up` does not start ingestion.
   The job command includes explicit feed-permission confirmation. Alternatively:

   ```bash
   python -m market_intelligence.services.playerintel.ingestion ingest --confirm-feed-permission
   ```

6. For Kubernetes, [playerintel.yaml](kubernetes/playerintel.yaml) declares a
   CronJob at **00:00, 06:00, 12:00, 18:00 UTC** (`0 */6 * * *`,
   `timeZone: Etc/UTC`). It is **suspended by default**. It uses a separate
   ingestion service account, `concurrencyPolicy: Forbid`, a 20-minute job
   deadline, and at most one retry. Configure separate
   `mi-playerintel-reader-config` and `mi-playerintel-ingest-config` Secrets,
   immutable image references, Workload Identity, and database grants before
   later deployment. Enabling the schedule requires an explicit approved
   change to `suspend`. This local Kubernetes configuration does not create a Cloud Scheduler job.

The job is not a sixth long-running service. Splitting public reads from the
scheduled job lets ingestion/model work run without occupying reader threads.
No performance improvement is claimed without benchmarking.

## Production Cloud Run ingestion

The ac215 production release configures and executes the `market-intel-playerintel-ingest`
Cloud Run job, then enables its six-hour Cloud Scheduler job after the execution succeeds.
It uses the shared MI runtime identity, production PlayerIntel corpus and bucket, and the
promoted service's immutable image. The job holds a PostgreSQL session advisory lock over feed
processing and RAG synchronization; overlapping attempts fail explicitly. Feed fetching,
Gemini extraction, storage, and RAG import may incur charges. See the
[release prerequisites and recovery procedure](../../../cfb-predictor/docs/continuous_deployment.md#production-playerintel-ingestion).

In addition to article and signal grants above, RAG sync needs SELECT/INSERT/UPDATE/DELETE on
`market_intel.playerintel_rag_files` and appropriate access to the PlayerIntel bucket and
Vertex AI corpus. Verify effective grants, including DELETE on both the signals and registry
tables, before release; reader readiness alone does not verify them. The schedule invokes a
Cloud Run execution asynchronously, so monitor execution results rather than interpreting a
successful Scheduler request as successful ingestion.

## askDilzafer: upcoming-game, subscriber-only RAG chat

The React app offers askDilzafer on PlayerIntel (choose an upcoming matchup) and
upcoming Gametime cards (open the card's askDilzafer control). Public injury reads
remain public; **each chat POST requires a verified Google token and current
subscriber approval**, not the CFB access code. Conversations remain in page
memory and are not saved as account history. Up to three previous exchanges are
sent with a question; prior answers are not accepted as retrieval evidence.

The legacy-compatible orchestrator proxy `/subscriber/askmike` forwards the browser's token
to `PLAYERINTEL_API_URL` at `/api/v1/subscribers/askmike`; the split gateway routes
that path to PlayerIntel. Gametime does not initialize its own model/RAG clients.
PlayerIntel initializes chat clients lazily, so public reads do not require AI
configuration. Missing chat configuration returns 503, not fabricated answers.

The server validates `game_id` against the first 100 visible canonical contests
and requires a future source-reported kickoff. No playoff/bracket inference is
performed. It selects at most 20 indexed, approved reports from completed current
articles, observed within seven days, with **exact case/whitespace-normalized
team names** matching either team. A known affected-game date must match the
matchup's UTC date. Unknown dates remain explicitly unresolved. This is not
verified team/player identity resolution; unmatched names produce no evidence.

Vertex retrieval is restricted to those files, not just a team name in the query.
Retrieved text must match the current serialized evidence. The model sees only
eligible source snippets and report context, treats questions/news/history as
untrusted data, and is instructed not to predict winners, scores, numeric injury
adjustments or betting actions. Citation quotes must be exact source excerpts;
eligible signal IDs are rechecked after generation to exclude concurrent
rejections/refreshes. Missing or invalid citations return insufficient evidence.
These checks do not prove every generated statement is correct; no live
model-quality evaluation has been performed. Source/uncertainty footnotes remain
visible beneath chat answers.

Budgets are atomic in PostgreSQL across replicas: **20 attempted questions per
subscriber per one-hour window**, including failed model attempts after budget
consumption. Two concurrent requests per PlayerIntel process are permitted;
additional requests return 429. Questions are limited to 600 characters and six
history messages of at most 1500 characters each. Ten exchanges are retained in
the current widget; switching games/accounts, closing it or clearing chat resets
its conversation.

### Manual activation (not performed)

1. Apply [012_playerintel_rag.sql](../../../Sql/market_intel/012_playerintel_rag.sql)
   after migration 011 on the approved development database. The new registry
   retains tombstones for external cleanup; the usage table stores only
   subscriber keys, window timestamps and counters, not questions/news/chat text.
2. Provision a **dedicated** Vertex RAG Engine corpus using the existing
   `create_managed_knn_corpus` helper if appropriate for the selected project and
   region. Configure `PLAYERINTEL_RAG_CORPUS` to its full
   `projects/.../locations/.../ragCorpora/...` name and `PLAYERINTEL_RAG_BUCKET`
   to an authorized staging bucket. Reusing the configured analyst corpus is
   rejected. Do not mix other corpora's registry/bucket settings during a sync.
3. Configure the reader's existing Secret/environment with the dedicated corpus,
   OAuth client, Gemini model, project and region. Grant subscriber-table SELECT,
   game/canonical-slate reads, registry SELECT, and SELECT/INSERT/UPDATE on
   `askmike_usage`. It also needs Vertex retrieval/generation permissions.
   The reader does not need bucket write or RAG import/delete permissions.
   A separate `GAMEDAY_DATABASE_USER` can retain the existing game-read identity.
4. Configure the ingestion identity with registry SELECT/INSERT/UPDATE/DELETE,
   claim-table reads, bucket staging/read/delete and RAG import/list/delete
   permissions. Confirm permission to index/display these bounded snippets.
   No full feed/article body is indexed or persisted.
5. Run a bounded manual backfill/retry:

   ```bash
   python -m market_intelligence.services.playerintel.ingestion sync-rag --confirm-feed-permission
   ```

   A session advisory lock prevents overlapping manual/scheduled syncs. Each
   pass processes at most 100 obsolete files and 100 pending signals. URIs are
   registered before upload/import, so interrupted operations can be retried.
   Replaced/rejected signals become ineligible for answers immediately, even
   before external cleanup completes. Obsolete RAG files and staging objects
   are removed on sync; failures remain retryable and exit nonzero. A pending
   backlog also exits nonzero; repeat the command until drained. Inspect logs
   before retrying rather than blindly increasing concurrency.
6. When the dedicated corpus is configured, the existing six-hour `ingest`
   command also synchronizes evidence after extraction, including retries for
   unchanged articles not yet indexed. The CronJob remains **suspended**.
   Do not enable it until the manual path, IAM/grants and model quality pass
   development verification. No cloud resource is provisioned automatically.

## Validation boundaries

### askDilzafer follow-up validation (local)

- The full MI suite passed **380 tests and 7 subtests**, without skips, using
  disposable PostgreSQL 16, with **79.93% line coverage** against the 70% gate.
  Registry migrations, both database drivers, retryable synchronization,
  current-evidence filtering, subscriber budgets and concurrency were exercised.
- **53 frontend tests** and **14 orchestrator proxy/API-contract tests** passed.
  The fixed proxy preserves rate-limit status and `Retry-After`.
- The final rebuilt image passed **25 split-service HTTP smoke checks**;
  its installed ingestion CLI exposes both `ingest` and `sync-rag`.
  TypeScript/Vite, ESLint, Ruff, both Compose configurations and Kubernetes
  rendering passed. Vite still reports the existing large shared-chunk warning.
- Browser checks used the actual React app and orchestrator fixed proxies with
  synthetic subscriber authentication, reports and answers: upcoming-game
  selection, cited chat on PlayerIntel and Gametime, bounded follow-up history,
  clear chat, sign-out, footnotes and no horizontal overflow at 390px.
  The Gametime fixture does not implement forecast analysis and returned an
  explicit 503 for that separate panel; askDilzafer worked independently.
- No real Gemini generation, Vertex retrieval/import or corpus creation was
  tested. Live retrieval fidelity, model answer quality, production throughput
  and deployment readiness remain unverified. Temporary test resources were
  removed; cloud migration, IAM and schedule activation remain manual.

### Earlier public-reader validation

The React migration was checked with 12 focused frontend/layout tests, 13
orchestrator proxy/API-contract tests, and 53 MI redirect/profile tests.
The TypeScript/Vite production build, ESLint, Ruff and Compose configuration
checks passed. Browser checks used the actual fixed proxy with synthetic
injury records: desktop light/dark themes, 390px mobile with no horizontal
overflow, footnote navigation, explicit 503/retry recovery and empty state.
The legacy service page redirected to the React app when configured.
These checks do not activate ingestion, migrate Cloud SQL, or deploy services.

Unit tests exercise public access, validation, safe source scoping, extraction
failures, automatic low-confidence acceptance, retries, warnings, and startup
isolation. Disposable PostgreSQL tests apply migration 011 twice, exercise
claim fencing, deduplication, source refresh, publication/conflict/rejection
behavior, and verify that manually reviewed signals are untouched. Both
psycopg2 and pg8000 database paths are exercised.

The Compose smoke override uses synthetic injuries and fake cloud/auth; it
never invokes real Gemini or writes to Cloud SQL. A live read-only feed check
on December 10, 2026 parsed 50 entries, all with accepted-source links.
That check did not run extraction or persist source content.

Initial Playerintel validation results on December 10, 2026 are recorded below.
For the later source reorganization, installed-package checks, and full-suite
results, see [source-layout follow-up validation](README.md#performance-and-remaining-validation).

- **340 tests and 7 subtests passed**, no skips, with **78.91% line coverage**,
  above the existing 70% gate, using disposable PostgreSQL 16.
- Ruff 0.12.0 passed across the MI service.
- Five healthy API containers plus the gateway passed **22 HTTP smoke checks**,
  including unauthenticated public Playerintel access and unchanged subscriber
  authorization on the other services.
- Browser checks verified displayed source/approval warnings, filter forwarding,
  an explicit HTTP 503 error, retry recovery, an empty state, and no horizontal
  overflow at a 390-pixel viewport.
- Kubernetes rendering produced 22 objects, including six Deployments (five
  APIs plus gateway) and one CronJob. The exact UTC schedule, suspended state,
  separate job identity, and `Forbid` overlap policy were checked locally.
  No cluster admission or execution was tested.

No cloud migration, IAM grant, real feed-to-Gemini ingestion, production
deployment, or scheduled job activation is part of this implementation.
