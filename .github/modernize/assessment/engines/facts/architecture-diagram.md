# Architecture Diagram

Current Better Bettor MVP, based on the ingestion and Market Intelligence
implementation and deployment configuration. This describes implemented paths,
not the broader multi-agent vision in the root README or a certification that
every cloud integration is healthy.

## Application Architecture

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart TD
    subgraph ClientLayer["Analyst access"]
        AnalystBrowser["Browser - HTML and JavaScript dashboard"]
        GoogleIdentity["Google Identity - verified ID tokens"]
        LocalProxy["Optional local Cloud Run IAM proxy"]
    end
    subgraph WebLayer["Cloud Run - market-intel"]
        AnalystApi["FastAPI - analyst API and dashboard"]
        ReportWorker["Authenticated report worker"]
        ReadMonitor["Read-only pipeline monitoring API"]
    end
    subgraph IngestLayer["Compute Engine VM - Docker Compose"]
        HostTimers["systemd timers and host launcher"]
        OddsJob["Odds container - daily 12:15 UTC"]
        ScoresJob["Scores container - adaptive polling"]
        HostCollector["Host observer - every five minutes"]
        SqlProxy["Cloud SQL Auth Proxy container"]
        HostJournal["Journal and independent JSONL events"]
    end
    subgraph StorageLayer["Cloud SQL PostgreSQL - bettor_db"]
        GameData[("game_tracker - games, odds and scores")]
        NewsData[("market_intel - reports and injury signals")]
        OpsData[("pipeline_ops - runs and host observations")]
    end
    subgraph IntegrationLayer["External services and managed infrastructure"]
        SportsApi["The Odds API"]
        PublicReports["Public HTTPS reports and feeds"]
        TaskQueue["Cloud Tasks - processing queue"]
        GeminiApi["Vertex AI - Gemini"]
        ContentStore[("Cloud Storage - permitted report content")]
        RagStore[("Vertex AI RAG Engine - RagManagedDb")]
        CloudLogs["Cloud Logging and Monitoring"]
    end
    subgraph DeliveryLayer["Container delivery"]
        HubRegistry["Docker Hub - ingestion release image"]
        WebRegistry["Cloud Build and Artifact Registry"]
    end

    AnalystBrowser -->|"sign in"| GoogleIdentity
    AnalystBrowser -->|"IAM-only access option"| LocalProxy
    LocalProxy -->|"forward requests"| AnalystApi
    AnalystBrowser -->|"HTTPS when ingress permits"| AnalystApi
    AnalystApi -->|"verify token and team allowlist"| GoogleIdentity
    AnalystApi -->|"report submissions"| TaskQueue
    TaskQueue -->|"OIDC delivery to same Cloud Run service"| ReportWorker
    ReportWorker -->|"fetch authorized public sources"| PublicReports
    ReportWorker -->|"extract grounded injury signals"| GeminiApi
    ReportWorker -->|"stage permitted text and uploads"| ContentStore
    ReportWorker -->|"index permitted text"| RagStore
    ReportWorker -->|"persist processing and signals"| NewsData
    AnalystApi -->|"review reports and signals"| NewsData
    AnalystApi -->|"link reports to known games"| GameData
    AnalystApi -->|"retrieve evidence for questions"| RagStore
    AnalystApi -->|"answer questions and score sources"| GeminiApi
    AnalystApi -->|"evaluate public documentation"| PublicReports
    AnalystApi -->|"Pipelines tab"| ReadMonitor
    ReadMonitor -->|"SELECT coverage"| GameData
    ReadMonitor -->|"SELECT run and host history"| OpsData
    HostTimers -->|"daily invocation"| OddsJob
    HostTimers -->|"quarter-hour evaluation"| ScoresJob
    HostTimers -->|"five-minute invocation"| HostCollector
    OddsJob -->|"historical noon snapshot"| SportsApi
    ScoresJob -->|"recent scores when gate permits"| SportsApi
    ScoresJob -->|"read active-game gate"| SqlProxy
    OddsJob -->|"write game data and telemetry"| SqlProxy
    ScoresJob -->|"write scores and telemetry"| SqlProxy
    HostCollector -->|"persist host snapshot"| SqlProxy
    SqlProxy -->|"authenticated encrypted connection"| GameData
    SqlProxy -->|"authenticated encrypted connection"| OpsData
    HostTimers -->|"launch outcomes"| HostJournal
    HostCollector -->|"independent host evidence"| HostJournal
    HostJournal -.->|"Ops Agent collection requires setup"| CloudLogs
    AnalystApi -->|"service and request logs"| CloudLogs
    HubRegistry -->|"pull release during VM deployment"| OddsJob
    HubRegistry -->|"same image with another command"| ScoresJob
    WebRegistry -->|"deploy web image"| AnalystApi
```

### Technology Stack Summary

| Layer | Technology | Version | Purpose |
|---|---|---|---|
| Browser | HTML, CSS, JavaScript, Google Identity | Browser-native; identity SDK | Analyst workflows and read-only Pipelines tab |
| Web runtime | Python, FastAPI, Uvicorn | Python 3.11+; manifest minimums FastAPI 0.115 and Uvicorn 0.30 | One Cloud Run service hosts dashboard, API and task worker |
| Ingestion | Python, requests, psycopg2 | Python 3.11 image; locked dependencies | Date-driven odds ingestion and adaptive score updates |
| Scheduling | Linux systemd, Docker Compose | Compose 2.20+ or newer major | Separate one-shot odds and scores containers |
| Database | Cloud SQL PostgreSQL | Server version not verified here | Shared database with separate application and telemetry schemas |
| Web database transport | Cloud SQL Python Connector, pg8000 | Locked dependencies | IAM database authentication; direct URL also supported |
| VM database transport | Cloud SQL Auth Proxy | Compose pins 2.26.2-alpine | Attached VM identity plus configured PostgreSQL login |
| Async processing | Cloud Tasks | Managed | OIDC-authenticated report-processing delivery |
| AI and retrieval | Vertex AI Gemini, RAG Engine | Deployment default gemini-2.5-flash | Injury extraction, evidence-grounded Q&A and source evaluation |
| Content | Cloud Storage | Managed | Authorized uploads and policy-permitted report text |
| Distribution | Docker Hub; Cloud Build and Artifact Registry | Versioned releases | Ingestion images versus separate Cloud Run images |
| Observability | Run ledger, host JSONL, journald, Cloud Logging | Application-defined | Separate scheduler, fetch, write and infrastructure evidence |

### Data Storage & External Services

Cloud SQL instance `l3d-labs-database` contains `bettor_db`. `game_tracker`
holds games, market snapshots and scores; `market_intel` holds report versions,
injury signals, review events and source evaluations; `pipeline_ops` holds run
attempts and host observations. The web runtime uses IAM database
authentication; VM containers reach the database through their dedicated
proxy. The current instance was reported to require public-IP proxy mode.

Cloud Tasks invokes the worker in the same Cloud Run service, not a separately
deployed worker. Cloud Storage stages permitted content for RAG Engine;
retrieval uses its managed database, not a vector store in Cloud SQL.
Odds and scores use The Odds API; CFBD historical backfill is a separate
manual utility, not part of the recurring schedule shown here.

### Key Architectural Decisions

- Separate deployment and scheduling boundaries: Cloud Run serves analyst
  workflows, while a VM schedules ingestion. The web application has no
  Docker socket, SSH, VM control or paid ingestion/replay endpoint.
- Separate authentication boundaries: browser Google tokens plus team
  allowlist, Cloud Tasks OIDC, and cloud service identities. The monitoring
  repository uses read-only transactions and reader grants; the web identity
  still has the distinct write privileges required by analyst workflows.
- Separate evidence: successful scheduler evaluation, provider fetch, and
  committed database write are not interchangeable. Telemetry persistence
  is fail-open; independent host logs provide outage evidence when the
  database cannot be reached.

## Component Relationships

<!-- mermaid-checked: no \n, no em-dash/en-dash, no {} in labels, subgraphs are id["label"], arrows are -->|"label"|, all subgraphs closed by end, ids unique -->
```mermaid
flowchart LR
    subgraph ComponentPresentation["Presentation"]
        cDashboard["Analyst dashboard"]
        cRoutes["FastAPI analyst routes"]
        cTaskRoute["Task worker route"]
        cMonitorRoute["Pipeline monitoring routes"]
    end
    subgraph ComponentBusiness["Business logic"]
        cProcessor["Report processing"]
        cExtract["Injury extraction and evidence checks"]
        cQuestions["Evidence-bounded questions"]
        cSources["Source evaluation"]
        cLifecycle["Review, corrections, retry and deletion"]
        cHealth["Schedule and freshness interpretation"]
        cDaily["Date-driven daily odds"]
        cPoll["Adaptive score polling"]
    end
    subgraph ComponentData["Data access"]
        cNewsRepo["NewsRepository"]
        cOpsRepo["PipelineObservabilityRepository"]
        cDb["Web Database connection factory"]
        cGameWrites["Odds and score SQL writers"]
        cLedger["Telemetry lifecycle and metrics"]
        cContent["ContentStorage and RagEngine adapters"]
    end
    subgraph ComponentInfra["Infrastructure"]
        cAnalystAuth["Google token and allowlist verification"]
        cTaskAuth["Task identity verification"]
        cEnqueue["CloudTaskQueue adapter"]
        cLaunch["Host launcher and observer"]
        cLog["Independent host events"]
    end
    cDashboard -->|"authenticated requests"| cRoutes
    cDashboard -->|"read-only requests"| cMonitorRoute
    cAnalystAuth -.->|"guards"| cRoutes
    cAnalystAuth -.->|"guards"| cMonitorRoute
    cTaskAuth -.->|"guards"| cTaskRoute
    cRoutes -->|"enqueue submitted report"| cEnqueue
    cEnqueue -.->|"asynchronous task delivery"| cTaskRoute
    cTaskRoute -->|"process report"| cProcessor
    cProcessor -->|"extract grounded claims"| cExtract
    cProcessor -->|"store and index permitted content"| cContent
    cProcessor -->|"claim and persist result"| cNewsRepo
    cRoutes --> cQuestions
    cRoutes --> cSources
    cRoutes --> cLifecycle
    cQuestions -->|"resolve active citations"| cNewsRepo
    cQuestions -->|"retrieve evidence"| cContent
    cSources --> cNewsRepo
    cLifecycle --> cNewsRepo
    cLifecycle -->|"remove superseded content"| cContent
    cNewsRepo --> cDb
    cMonitorRoute --> cOpsRepo
    cOpsRepo -->|"derive summary"| cHealth
    cOpsRepo -->|"read-only SQL"| cDb
    cLaunch --> cDaily
    cLaunch --> cPoll
    cLaunch -->|"collect host state"| cLog
    cLaunch -->|"persist host observation"| cLedger
    cDaily --> cGameWrites
    cPoll -->|"gate and ingest"| cGameWrites
    cDaily --> cLedger
    cPoll --> cLedger
    cLedger -->|"safe application events"| cLog
```

### Component Inventory

| Component | Layer | Type | Responsibility |
|---|---|---|---|
| Static dashboard | Presentation | HTML and JavaScript | Report workflows, reviews, questions, source evaluation, monitoring |
| Analyst and monitoring routes | Presentation | FastAPI endpoints | Verified users, validation, bounded responses and safe failures |
| Task route | Presentation | Internal worker endpoint | Accept only authorized Cloud Tasks identity |
| ProcessingService | Business | Orchestrator | Claim report, fetch/extract, store/index and persist result |
| Injury extraction | Business | Model and validation logic | Structured signals with evidence checks |
| QuestionAnsweringService | Business | Retrieval workflow | Ground answers in active, exact-quote-verified evidence |
| SourceEvaluationService | Business | Evaluation workflow | Score public provider documentation and retain human decisions |
| Lifecycle workflows | Business | API and service logic | Reviews, revisions, retries and audited deletion |
| Pipeline health rules | Business | Deterministic logic | Separate scheduler health, active-game cadence and fetch freshness |
| Daily odds entrypoint | Business | Container command | Latest elapsed noon UTC or explicit date; preserve future games |
| Score polling entrypoint | Business | Container command | Quarter-hour gate; hourly idle fetch or 15-minute active fetch |
| NewsRepository | Data access | PostgreSQL repository | Reports, signals, reviews, processing and evaluation state |
| PipelineObservabilityRepository | Data access | Read-only repository | Run history, coverage, quota and host snapshot; short summary cache |
| Database | Data access | Connection factory | Cloud SQL IAM connector or direct PostgreSQL URL |
| Game SQL writers | Data access | Ingestion persistence | Upserts and actual committed row-effect counts |
| Telemetry lifecycle | Data access | Context-local metrics and persistence | Runs, skips, safe errors, quota and host observation records |
| ContentStorage and RagEngine | Data access | Managed-service adapters | Authorized content storage, index lifecycle and retrieval |
| Authentication | Infrastructure | Request dependencies | Distinct analyst and task identity checks |
| CloudTaskQueue | Infrastructure | Queue adapter | Asynchronous processing with OIDC delivery |
| Host launcher and observer | Infrastructure | Host Python and systemd | Scheduled trigger IDs, exit status and five-minute snapshots |
| Host events | Infrastructure | JSONL and journal | Independent infrastructure evidence and optional centralized shipping |

## Current Deployment Evidence and Boundaries

- User-reported VM image dry-run and database-read checks succeeded.
- A user-reported scores run received 80 records and wrote 8 score rows.
  That run was labeled `manual`; it does not establish scheduled-launcher health.
- The last verified deployed summary endpoint returned HTTP 503 on Cloud Run
  revision `market-intel-00007-kcq`. Its cause is unresolved; local tests and
  disposable PostgreSQL checks passed, but do not prove production health.
- Observer installation and Ops Agent collection must be verified on the VM.
  A diagram edge does not assert that log shipping or alerts are configured.
- The MVP does not implement the root README's Jev dispatcher, predictive
  betting model, Kelly sizing, live commentary, wager settlement or coaching
  agent network. Gemini-backed workflows are not a deployed multi-agent router.

## Source References

- [Market Intelligence MVP](../../../../../market-intelligence/README.md)
- [Cloud Run deployment](../../../../../market-intelligence/scripts/deploy.sh)
- [Processing service](../../../../../market-intelligence/src/market_intelligence/services/core/processor.py)
- [Task adapter](../../../../../market-intelligence/src/market_intelligence/task_queue.py)
- [Monitoring repository](../../../../../market-intelligence/src/market_intelligence/pipeline_observability.py)
- [Ingestion deployment and scheduling](../../../../../odds-pipeline/deploy/README.md)
- [Compose services](../../../../../odds-pipeline/compose.yaml)
- [Database profile](../../../../../Sql/Game_tracker.md)
