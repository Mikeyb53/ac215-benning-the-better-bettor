# The Better Bettor: Application Design (Milestone 4)

The Better Bettor predicts college football scores, compares them with sportsbook lines, and incorporates an
LLM-driven "betting coach" to explain what the numbers mean. Users see every game of the week, research a
matchup, size a small weekly plan, lock it before kickoff, and grade it against the real results.
It is an educational project: the model has not been shown to beat the market, and the app says so.

This document covers the user interface, the solution and technical architecture, how data moves
through the system, the runtime flow of the main user actions, the API contract, and how the code
is organized. Testing is described in [testing.md](../testing.md).

**Contents**

1. [User interface](#1-user-interface)
2. [Solution architecture](#2-solution-architecture)
3. [Technical architecture](#3-technical-architecture)
4. [Data flow](#4-data-flow)
5. [Sequence diagrams](#5-sequence-diagrams)
6. [API contract summary](#6-api-contract-summary)
7. [Code organization](#7-code-organization)
8. [Known limitations and Milestone 5](#8-known-limitations-and-milestone-5)

---

## 1. User interface

### 1.1 Where the app started

Through Milestone 3 the UI was a single page served by the orchestrator: a form for one matchup,
the LLM's analysis as text, and the weekly plan as tables. It worked, but only as a developer
tool.

![Milestone 2 UI: prediction](../milestone2/images/ui_output_snap1.png)
![Milestone 2 UI: Monte Carlo plot](../milestone2/images/ui_output_monte_carlo.png)

### 1.2 Design direction

Expert feedback suggested the UI be as clean and inviting as possible, taking cues from prediction markets
and sportsbooks such as Kalshi, DraftKings and FanDuel. The app keeps the patterns that make those sites
easy to scan and intentionally omitted the ones that push people to bet more:

| Borrowed | From | Here |
|---|---|---|
| Probability first, in plain percentages | Kalshi | Every game shows the model's and the market's win chance side by side |
| A grid of game cards | DraftKings, FanDuel | This Week is a card per game, best bets first |
| A bet slip | DraftKings, FanDuel | Picks collect in a slip, where stakes are sized and the plan is locked |
| A portfolio page | brokerages | Track record: return, record, profit over time |

Design principles:

- **Probability first.** A bet is described by our chance versus the market's, not by a hunch.
- **One idea per card;** details are one click away (the matchup page).
- **Honest by default.** A "paper picks" banner stays up until a backtest shows an edge, stakes are
  capped, and a locked plan can't be edited, so the track record can't be cherry-picked.
- **Every call has a loading state, an empty state and an error state.**
- **Look:** Harvard crimson (`#A51C30`) on cream (`#F4EFE3`) for the course, colors only, no
  insignia. Losses are a muted brown rather than red, so they don't compete with the brand color.
  Helmets are one generic drawing filled with each team's colors from College Football Data, which
  avoids using any team's trademarked logo.

### 1.3 Mockups

We mocked up four screens before building them, in crimson and cream and (as the alternative we
considered) blue. The mockups use sample data.

<!-- Screenshots of the mockup canvas: export each artboard and save under docs/milestone4/images/ -->
![Mockup: This Week](images/mockup_this_week.png)
![Mockup: Matchup](images/mockup_matchup.png)
![Mockup: Bet slip](images/mockup_bet_slip.png)
![Mockup: Track record](images/mockup_track_record.png)

### 1.4 The built screens

| Screen | Route | What it does |
|---|---|---|
| **This Week** | `/` | Every FBS game of the upcoming (or chosen) week as a card: predicted score, line, model vs market win chance, the best bet and its expected value, tagged *Value*, *Caution: far from market* or *No value bet*. Filters, team search, a week picker and **Refresh data** (re-downloads the season's stats for the model and reloads the coach's vector store). |
| **Matchup** | `/matchup?home=…&away=…` | The scoreboard with 50% ranges, the predicted margin against the line, our side of each bet, the score distributions, recent news, and the **Betting coach**: the LLM's analysis streamed as it is written, then **Ask the coach** for follow-up questions. |
| **Bet slip** | `/slip` | The chosen bets, sizing settings (bankroll, Kelly fraction, caps), **Suggest stakes**, a simulated summary of the week, and **Lock plan**. |
| **Track record** | `/track` | Return on stakes, record, beat-the-close rate, margin error against the closing line, a profit chart, a table by week, and **Update results**. |

<!-- Screenshots of the running app (docker compose up; http://localhost:3000) -->
![This Week](images/app_this_week.png)
![Matchup with the coach](images/app_matchup.png)
![Bet slip](images/app_bet_slip.png)
![Track record](images/app_track_record.png)

### 1.5 Primary user flows

```mermaid
flowchart LR
    subgraph Weekly["1. The weekly plan (before kickoff)"]
        A1[This Week] -->|Add to slip| A2[Bet slip] -->|Suggest stakes| A3[Simulated week] -->|Lock plan| A4[Plan locked]
    end
    subgraph Research["2. Researching a game"]
        B1[Game card] -->|Details| B2[Matchup] --> B3[Coach's analysis streams in] -->|Ask the coach| B4[Follow-up answer]
    end
    subgraph Results["3. After the games"]
        C1[Track record] -->|Update results| C2[Weeks graded] --> C3[Season record and profit chart]
    end
```

The access code (needed for anything that costs money or writes data) is asked for in place, the
first time a screen needs it, and kept for the browser session.

---

## 2. Solution architecture

The app is a set of small services, each with one job, behind one public API.

```mermaid
flowchart LR
    U(("User's browser"))
    subgraph App["The Better Bettor"]
        FE["Frontend<br/>React app on nginx"]
        OR["Orchestrator<br/>public API, betting math, LLM coach"]
        ETL["ETL worker<br/>stats, schedules, lines"]
        REG["Regression service<br/>score model + Monte Carlo"]
        VDB[("Vector store<br/>Qdrant: team stats + betting guidance")]
        PLANS[("Plans store<br/>locked plans, results")]
    end
    subgraph External["Outside services"]
        CFBD["College Football Data API"]
        LLM["Anthropic API<br/>Claude"]
        EXA["Exa news search<br/>optional"]
    end
    subgraph ML["Training (Vertex AI)"]
        PIPE["Pipeline: prepare, train,<br/>backtest, evaluate"]
        MLB[("ML bucket<br/>production/ model + calibration")]
        WB["Weights & Biases"]
    end

    U --> FE -->|"/api/*"| OR
    OR --> ETL --> CFBD
    OR --> REG
    OR <--> VDB
    OR <--> PLANS
    OR --> LLM
    OR -.-> EXA
    PIPE --> MLB --> REG
    MLB -.->|calibration| OR
    PIPE -.-> WB
```

| Component | Responsibility | Talks to |
|---|---|---|
| **Frontend** | The four screens. Static files served by nginx, which also forwards `/api/*` to the orchestrator, so the browser only ever talks to one origin. | Orchestrator |
| **Orchestrator** | The only public API. Runs the betting math (edge, probabilities, expected value, Kelly stakes, grading), retrieves context from the vector store, calls the LLM, and stores plans. Guards costly endpoints with an access code. | Everything below |
| **ETL worker** | Downloads game stats, schedules, final scores and betting lines from College Football Data; writes the stats file the model reads; turns stats into text documents for retrieval; adds team colors to each week's games. | CFBD |
| **Regression service** | Loads the promoted model and predicts both teams' scores by Monte Carlo: it samples each team's recent games and runs them through the model many times, giving a median and a 50% range. | Stats file, ML bucket |
| **Vector store** | Qdrant. Season stats as text, plus a small library of betting-guidance notes, embedded with `bge-small-en-v1.5`, so the coach's analysis is grounded in retrieved facts. | Orchestrator only |
| **Plans store** | Locked weekly plans and graded results, write-once. A Cloud Storage bucket in production, a Docker volume locally. | Orchestrator only |
| **Training pipeline** | Vertex AI Pipeline that prepares data, trains, backtests a held-out season against real lines, and promotes the model and its calibration only if they pass the checks. Every run is tracked in W&B. | ML bucket, W&B |

**Deployments.** Locally everything runs in Docker Compose (the frontend at
`http://localhost:3000`). In production the three Python services run on Cloud Run: the
orchestrator is public, the ETL and regression services are private and accept only the
orchestrator's service account, and secrets come from Secret Manager. Cloud Logging and Cloud
Monitoring collect structured logs, metrics and alerts ([monitoring.md](../monitoring.md)).

---

## 3. Technical architecture

| Layer | Technologies |
|---|---|
| Frontend | React 19, TypeScript 5.8, React Router 7, Tailwind CSS 4, Vite 6, `react-markdown` for the coach's text; served by nginx 1.27 |
| API and services | Python 3.12, FastAPI, Pydantic, httpx, Uvicorn |
| LLM and retrieval | Anthropic Messages API (Claude) with streaming; Qdrant 1.12 with fastembed (`BAAI/bge-small-en-v1.5`); Exa search for news (optional) |
| Model | scikit-learn 1.6.1 gradient boosting, Monte Carlo sampling with NumPy and SciPy |
| Data | College Football Data API; pandas; CSV with a data-version fingerprint |
| ML workflow | Vertex AI Pipelines (Kubeflow Pipelines SDK), Vertex AI custom jobs, Weights & Biases |
| Cloud | Google Cloud Run, Cloud Storage, Secret Manager, Artifact Registry, Cloud Logging and Monitoring |
| Tooling | Docker and Docker Compose, `uv`, npm, GitHub Actions; ruff and ESLint; unittest, Vitest, Testing Library, Playwright |

Design patterns and the reasons for them:

- **One public API in front of private services** (an API gateway / backend-for-frontend). The
  browser sees only the orchestrator; the scrapers and the model can't be reached from the
  internet, and only one service needs the access code and the LLM key.
- **Same-origin reverse proxy.** nginx serves the app and forwards `/api/*`, so there is no CORS to
  configure and the same container works locally, on Cloud Run, or in Kubernetes.
- **Deterministic math, LLM for words.** Every number (probabilities, edges, expected value, stakes,
  grades) is computed in plain, tested Python. The LLM gets those numbers and retrieved stats and
  explains them; its instructions forbid recomputing or inventing figures.
- **Retrieval-augmented generation.** The coach is grounded in each team's retrieved season stats
  and in betting-guidance notes chosen for the game's situation.
- **Streaming with server-sent events.** The matchup page shows the numbers at once and types out
  the analysis while the LLM writes it, instead of a long blank wait for the whole answer.
- **Stateless follow-ups.** Ask the coach sends the game's context and the conversation back with
  each question, so any orchestrator instance can answer it; this is what lets the API scale out.
- **Write-once records.** A locked plan can't be overwritten (a second lock returns 409), so the
  track record is honest.
- **Champion/challenger promotion.** A newly trained model reaches production only if it passes the
  pipeline's checks against the current one; the old files are archived for rollback.
- **Resilience.** Calls to College Football Data retry with backoff; cosmetic extras (team colors,
  news) never fail a request; upstream failures become clear 502s, and the caller's own mistakes
  (an unknown team) keep their 400/404.
- **Configuration from the environment.** The same images run locally and in the cloud;
  `.env` or Secret Manager supply keys, and nothing secret is baked into an image.

---

## 4. Data flow

From raw data to the screen:

```mermaid
flowchart LR
    subgraph Ingestion
        C1["CFBD: advanced stats,<br/>games, PPA"]
        C2["CFBD: schedule,<br/>betting lines, scores"]
        C3["CFBD: team colors"]
    end
    subgraph Preprocessing["Preprocessing (ETL worker)"]
        P1["Flatten + merge three tables<br/>into team-games: complete_df.csv"]
        P2["Data version<br/>fingerprint"]
        P3["Stats as text documents"]
        P4["Week slate: FBS games,<br/>best line per game"]
    end
    subgraph Model["Model and retrieval"]
        M1["Regression service:<br/>Monte Carlo score prediction"]
        M2["Embeddings into Qdrant"]
    end
    subgraph API["Orchestrator"]
        A1["Betting math: edge,<br/>win chance, EV"]
        A2["Ranking, Kelly stakes,<br/>grading"]
        A3["Prompt with numbers, stats,<br/>guidance, news; LLM"]
    end
    F["Frontend screens"]

    C1 --> P1 --> M1
    P1 --> P2
    P1 --> P3 --> M2 --> A3
    C2 --> P4 --> A1
    C3 --> P4
    M1 --> A1 --> A2 --> F
    A1 --> A3 --> F
```

The training data path is separate: the static 2018–2025 team-games file goes through the Vertex
AI Pipeline (prepare, train, backtest on the 2025 season with only earlier weeks' stats, evaluate),
and only a model that passes the checks is copied to `production/`, where the regression service
loads it. The backtest's calibration (home-field points, margin spread) is used by the
orchestrator's betting math.

---

## 5. Sequence diagrams

### 5.1 Researching a game: the streamed coach and a follow-up

```mermaid
sequenceDiagram
    actor User
    participant FE as Frontend
    participant OR as Orchestrator
    participant REG as Regression
    participant ETL as ETL worker
    participant VDB as Qdrant
    participant LLM as Anthropic API

    User->>FE: Details on a game card
    FE->>OR: POST /predict/stream {home_team, away_team, season}
    OR->>REG: POST /predict
    REG-->>OR: scores, 50% ranges, plot
    OR->>ETL: GET /odds
    ETL-->>OR: spread, moneylines
    Note over OR: betting math: edge, win chance, EV
    OR->>VDB: team stats + betting guidance
    VDB-->>OR: retrieved text
    OR-->>FE: event: matchup (all the numbers + context)
    FE-->>User: scoreboard, bets table, news
    OR->>LLM: stream the analysis
    loop as the LLM writes
        LLM-->>OR: text
        OR-->>FE: event: delta
        FE-->>User: analysis types out
    end
    OR-->>FE: event: done
    User->>FE: Ask the coach a question
    FE->>OR: POST /ask {context, history, question}
    OR->>LLM: stream the answer
    LLM-->>OR: text
    OR-->>FE: delta events, then done
    FE-->>User: the answer types out
```

### 5.2 The weekly plan: from This Week to a locked plan

```mermaid
sequenceDiagram
    actor User
    participant FE as Frontend
    participant OR as Orchestrator
    participant ETL as ETL worker
    participant REG as Regression
    participant PL as Plans store

    User->>FE: open This Week
    FE->>OR: GET /status
    OR-->>FE: access code required? paper mode?
    FE->>OR: POST /week {season} with X-Access-Code
    OR->>ETL: GET /slate (upcoming week)
    ETL-->>OR: games, best lines, team colors
    OR->>REG: POST /predict_batch
    REG-->>OR: every game's scores
    Note over OR: analyze each game, rank one best bet per game
    OR-->>FE: games + opportunities
    User->>FE: Add to slip (x2), open Bet slip, Suggest stakes
    FE->>OR: POST /allocate {bankroll, opportunities, Kelly, caps}
    OR-->>FE: stakes + simulated week
    User->>FE: Lock plan
    FE->>OR: POST /lock {week, allocation}
    OR->>PL: write weeks/2026/week-12/plan.json (write-once)
    PL-->>OR: saved
    OR-->>FE: bets, total staked
    FE-->>User: Plan locked
```

After the games, **Update results** calls `POST /grade`: the orchestrator re-reads each locked
week's slate (now with final scores and closing lines), grades every bet, saves `results.json`, and
returns the season record that the Track record shows.

---

## 6. API contract summary

The public API is the orchestrator's. Its OpenAPI documentation is generated from the code and
served at `/docs` (Swagger UI) and `/redoc`; [api.md](../api.md) has more detail and a curl
walk-through. 🔒 = needs the `X-Access-Code` header when the server has a code set.

| Method | Path | Request | Response |
|---|---|---|---|
| GET | `/health` | | `{status}` |
| GET | `/status` | | `{access_code_required, paper_mode, backtest_season, settings}` |
| POST 🔒 | `/predict` | `{home_team, away_team, season, refresh}` | `{predicted_score, odds, betting_analysis, narrative, coach_topics, news, plot_png_base64}` |
| POST 🔒 | `/predict/stream` | same as `/predict` | server-sent events: `matchup` (the numbers and `context`), `delta` (analysis text), `done` or `error` |
| POST 🔒 | `/ask` | `{context, history: [{role, content}], question}` | server-sent events: `delta`, then `done` or `error` |
| POST 🔒 | `/week` | `{season, week?, refresh}` | `{season, week, games, opportunities, skipped}` |
| POST | `/allocate` | `{bankroll, opportunities, kelly_multiplier, max_bet_pct, max_total_pct, include_caution}` | `{bets: [... stake, to_win, expected_profit], total_staked, expected_profit, prob_losing_week, profit_10th_percentile, profit_90th_percentile, ...}` |
| POST 🔒 | `/lock` | `{week, allocation}` (the `/week` and `/allocate` responses) | `{path, bets, total_staked, excluded_started}`; 409 if the week is already locked |
| POST 🔒 | `/grade` | `{season}` | the same season record as `/performance` |
| GET | `/performance` | `?season=` | `{season, weeks: [...], totals: {record, staked, profit, roi, beat_closing_line_pct, model}}` |

Errors: 401 for a missing or wrong access code, 422 for an invalid request (the field is named),
400/404 passed through from the services when the caller can fix it (an unknown team, no line yet),
502 when a service or College Football Data fails.

The internal services (private on Cloud Run, called only by the orchestrator):

| Service | Endpoints |
|---|---|
| ETL worker | `GET /health`, `POST /ingest` (re-scrape and return documents for some teams), `POST /refresh` (re-scrape every team, and optionally return every team's documents for the vector store), `GET /odds` (one game's lines), `GET /slate` (a week's games, lines, scores and team colors) |
| Regression service | `GET /health`, `POST /predict` (one game, with a plot), `POST /predict_batch` (many games, no plots) |

---

## 7. Code organization

The repository separates the frontend, the backend services and the data-science code, and each
part has its own dependencies, tests and Dockerfile.

```
cfb-predictor/
├── frontend/                  FRONTEND: React + TypeScript
│   ├── src/
│   │   ├── pages/             one file per screen, each with its tests
│   │   ├── components/        layout, game card, logo and helmet, notices
│   │   ├── api.ts, sse.ts     the API client and the stream reader
│   │   └── cards.ts           API responses → what the screens show (plain functions)
│   ├── e2e/                   Playwright end-to-end test and its fake upstream
│   ├── nginx/                 serves the app, forwards /api to the orchestrator
│   └── Dockerfile
├── src/                       BACKEND and DATA SCIENCE: one folder per service
│   ├── orchestrator/          public API: app/ (FastAPI, betting math, LLM, storage), tests/
│   ├── etl_worker/            CFBD scraping, slate, odds, documents, tests/
│   ├── regression_service/    model serving and Monte Carlo, tests/
│   ├── vector_db/             Qdrant (stock image) and its smoke test
│   └── model_training/        DATA SCIENCE: trainer, backtest, evaluation, Vertex AI pipeline, tests/
├── training/                  the original notebook and the 2018–2025 training data
├── docs/                      API, deployment, monitoring, testing, and each milestone's write-up
├── scripts/                   Cloud Run deployment and monitoring setup
├── monitoring/                the Cloud Monitoring dashboard
├── docker-compose.yml         the whole app locally
└── ruff.toml                  Python lint rules
```

Inside the orchestrator, `main.py` holds only the HTTP layer; the logic lives in modules with no web
code: `betting.py` (edge, probabilities, expected value), `portfolio.py` (Kelly stakes and the
simulated week), `tracking.py` (plans and grading), `prompt.py` (the LLM's instructions),
`vectorstore.py`, `storage.py` and `clients.py` (calls to the other services). The same split holds
in the frontend: screens in `pages/`, display logic in `cards.ts`, and network code in `api.ts`.

---

## 8. Known limitations and Milestone 5

This section was written for Milestone 4 and updated for Milestone 5. Each item notes where it stands.

- **The model has no proven edge.** The 2025 backtest found it trails the closing line, so picks
  stay paper picks. The pipeline is the yardstick for trying to improve it.
  *Milestone 5:* the weekly retraining ([retraining.md](../retraining.md)) now applies that
  yardstick every week. Its first run, on the 2026 season, again calibrated the model's weight to
  0, so picks remain paper picks.
- **The new frontend isn't on Cloud Run yet.** The live app still serves the orchestrator's original
  page; Milestone 5 deploys the frontend container alongside the API.
  *Done:* the frontend runs on Cloud Run as `bettor-web`, and in Kubernetes as `web`.
- **One orchestrator instance on Cloud Run**, because the vector store runs inside it. Milestone 5
  moves to Kubernetes with Qdrant as its own service, which lets the API scale out (the stateless
  design above is ready for it).
  *Done on Kubernetes* ([gke_deployment.md](../gke_deployment.md)): Qdrant is its own StatefulSet
  and the orchestrator scales from 1 to 5 pods. A load test scaled it from 1 to 3 pods with no
  failed requests, once the health checks were given 5 seconds to answer a busy pod. Cloud Run
  still runs a single orchestrator with the vector store inside it.
- **Injury availability.** The "What the model doesn't know" card has a slot for distilled injury
  signals from the team's market-intelligence service, planned for Milestone 5.
  *Still open:* the card is a placeholder. The market-intelligence service's subscriber tools
  (Gametime, Gameplan, Gamehut) were added to the frontend instead, reached through the
  orchestrator's `/subscriber/*` routes; they need that service to be configured
  (`SUBSCRIBER_API_URL`).
