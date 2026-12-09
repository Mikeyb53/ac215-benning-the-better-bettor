# Testing

Every part of the app has automated tests, and GitHub Actions runs all of them, plus linting and
coverage checks, on every push and pull request that touches `cfb-predictor/`. No test calls a real
outside service: College Football Data, the Anthropic API, Google Cloud and W&B are replaced with
fakes, so the tests are fast, free and need no API keys.

## Strategy

| Level | What it checks | Where |
|---|---|---|
| **Unit** | One function or component on its own: the betting math, Kelly stakes, grading, prompt building, the CFBD retry logic, line choice, the frontend's number formatting and stream reader | every suite |
| **Integration** | Several parts working together through their real interfaces. Backend: each service's endpoints called with real request models, with only the services *behind* them faked. Frontend: whole screens rendered with the real router, state and components against a fake API | `src/*/tests/`, `frontend/src/pages/*.test.tsx` |
| **System (end-to-end)** | A real browser using the real frontend and the real orchestrator through a complete user flow; only the ETL and regression services are faked | `frontend/e2e/` |
| **Contract** | The published API: every endpoint is documented, guarded endpoints declare the access code and their errors, and every request field is described | `src/orchestrator/tests/test_api_docs.py` |

## Tools

| Part | Tools |
|---|---|
| Python services | `unittest` (standard library), `unittest.mock`, FastAPI's `TestClient`; `coverage.py` for coverage; `ruff` for linting |
| Frontend | Vitest, Testing Library (React and user-event), jsdom; V8 coverage through Vitest; ESLint and TypeScript |
| End-to-end | Playwright (Chromium in CI) |
| CI | GitHub Actions: `.github/workflows/cfb-predictor-tests.yml` |

## What each suite covers

| Suite | Tests | Covers |
|---|---|---|
| `src/orchestrator` | 64 | `/predict`, `/predict/stream` and `/ask` (streamed events, errors before and during the stream, the follow-up conversation), `/week` (including a refresh reloading the vector store), `/allocate`, `/lock` (write-once, path validation, games already started), `/grade` and `/performance`; the betting math, Kelly stakes and the simulated week, grading and closing-line value, local and bucket storage, the access code, CORS, Cloud Run settings, the market-intelligence subscriber proxy and its deploy settings, and the API documentation contract |
| `src/etl_worker` | 35 | CFBD retries and timeouts, clear errors instead of empty tables, atomic writes of the stats file, the data-version record, the retrieval documents (season summaries with ranks, recent games, close matches for misspelled teams) and returning them for every team on a refresh, the upcoming-week rule (moving on once every game has kicked off, then into the postseason weeks), the slate (FBS games only, bowl and playoff games split into seven-day weeks, best line per game, team colors and what happens when they can't be fetched), odds and neutral sites |
| `src/regression_service` | 8 | Model loading, single and batch predictions, reproducible Monte Carlo seeds, early-season games that can't be simulated yet |
| `src/model_training` | 44 | Data validation, merging the season's newest team-games into the training data, training on the right seasons, the backtest (no future data leaks in; refuses a model trained on the test season), calibration, champion vs. challenger on the same held-out data, the promotion checks and archiving, and the Kubeflow pipeline's four steps. Two tests read the real 2018–2025 training file and skip if it isn't there |
| `deployment/gke` | 3 | The Pulumi program run against Pulumi's mocks: the Autopilot cluster, service names matching Docker Compose, Qdrant as its own service, images, secrets from Secret Manager, the bucket volumes, the autoscalers, the single public address, resource requests, and the health checks' 5-second timeout |
| `frontend` (unit and integration) | 124 | Formatting and card logic; the stream reader (including events split across network chunks); the home page's week of games (loading, empty, error, access code, filters, search, the slip, team colors, Refresh data, the bowl weeks in the week picker); Matchup (streamed analysis, follow-ups, errors part way, missing game, the margin chart); Bet slip (stakes, summary, lock, already locked, kickoff warning); Track record (record, chart, grading, empty and error states); the theme toggle; and the market-intelligence subscriber tabs (sign-in, Gametime, Gameplan, Gamehut) |
| `frontend/e2e` (system) | 1 | The weekly flow: access code → the week's ranked cards → Add to slip → Suggest stakes → Lock plan → the locked week on the Track record |

**279 tests in all.**

## Coverage

Line coverage of application code (tests excluded), as measured in CI. CI fails any suite that
drops below **70%**, Milestone 5's requirement (Milestone 4 asks for 50%).

| Suite | Coverage |
|---|---|
| orchestrator | 80% |
| etl_worker | 83% |
| regression_service | 78% |
| model_training | 89% |
| gke_deployment | 99% |
| frontend | 98.0% |

Each CI run adds a per-file coverage table to the run's summary page on GitHub.

### What lacks tests

The least-covered modules, and why:

| Module | Coverage | Why, and what's next |
|---|---|---|
| `orchestrator/app/retrieval_demo.py` | 0% | A command-line demo for showing retrieval by hand; not used by the app |
| `orchestrator/app/vectorstore.py` | ~53% | Search and snapshots need a real embedding model; the endpoint tests mock it |
| `etl_worker/etl.py` | ~57% | The three CFBD downloads; the error paths are tested, the column flattening only end to end |
| `regression_service/predictor.py` | ~67% | The Monte Carlo plot drawing isn't checked |
| `*/cloud_logging.py` | ~63% | The JSON log format used on Cloud Run |
| `orchestrator/app/storage.py` | ~69% | The local-folder store is tested; the Cloud Storage branch only partly |

## Running the tests yourself

All commands run from the repository root unless noted. The Python services need
[uv](https://docs.astral.sh/uv/) and Python 3.12 (scikit-learn 1.6.1, pinned to match the saved
model, has no wheels for newer Pythons); the frontend needs Node 22 or newer.

### Python services

```bash
cd cfb-predictor/src/orchestrator          # or etl_worker, regression_service
uv run --python 3.12 --frozen python -m unittest discover -s tests -v
```

```bash
cd cfb-predictor/src/model_training        # the pipeline tests need the pipeline group
uv run --python 3.12 --frozen --group pipeline python -m unittest discover -s tests -v
```

One test: `uv run --python 3.12 --frozen python -m unittest tests.test_streaming.AskTests -v`.

The GKE program's tests run the same way from `cfb-predictor/deployment/gke`
(`uv run --frozen python -m unittest discover -s tests -v`), or in the deployment container that
`scripts/gke_shell.sh` opens.

With coverage, the way CI measures it (from a service's folder):

```bash
uv run --python 3.12 --frozen --with coverage coverage run --source=. --omit='tests/*' -m unittest discover -s tests
uv run --python 3.12 --frozen --with coverage coverage report --show-missing
```

Linting, from `cfb-predictor/`:

```bash
uvx ruff@0.12.0 check src
```

### Frontend

```bash
cd cfb-predictor/frontend
npm ci
npm run lint
npm run typecheck
npm test                 # or: npm run coverage (writes coverage/index.html)
npm run build
```

### End-to-end

Playwright starts the fake upstream, the orchestrator (with uv) and the frontend itself, and uses a
fresh temporary folder for plans:

```bash
cd cfb-predictor/frontend
npx playwright install chromium        # once
npm run e2e
```

To use an installed browser instead of Playwright's Chromium, set `PW_CHANNEL=msedge` (or `chrome`).
If the orchestrator can't run directly (on our Windows laptops, Smart App Control blocks Python's SSL
library), start it in Docker on port 8100 first (Docker Desktop, which provides `host.docker.internal`);
Playwright then reuses it:

```bash
docker run -d --name bettor-e2e-api -p 8100:8100 -v "$PWD/../src/orchestrator:/src:ro" -w /src \
  -e UV_PROJECT_ENVIRONMENT=/tmp/venv -e ETL_URL=http://host.docker.internal:8101 \
  -e REGRESSION_URL=http://host.docker.internal:8101 -e QDRANT_URL= -e PLANS_DIR=/tmp/plans \
  -e DATA_DIR=/tmp/plans -e ACCESS_CODE=e2e-access-code -e ANTHROPIC_API_KEY=unused \
  ghcr.io/astral-sh/uv:python3.12-bookworm-slim uv run --frozen uvicorn app.main:app --host 0.0.0.0 --port 8100
PW_CHANNEL=msedge npm run e2e
docker rm -f bettor-e2e-api
```

Other checks: `./src/vector_db/tests/smoke.ps1` (PowerShell, from `cfb-predictor/`) tests that the
Qdrant container answers and keeps its data across a restart.

## Continuous integration

`.github/workflows/cfb-predictor-tests.yml` runs eight jobs in parallel; a pull request can't be
trusted until all are green. On `main` the deploy workflow runs the same jobs first, and deploys
only if they pass.

| Job | Runs |
|---|---|
| `lint (ruff)` | ruff over all Python services; findings are annotated on the pull request's lines |
| `orchestrator`, `etl_worker`, `regression_service`, `model_training`, `gke_deployment` | the suite with coverage, the coverage report (also on the summary page), and the 70% floor |
| `frontend` | `npm ci`, ESLint, TypeScript, Vitest with coverage and its 70% floor, the production build |
| `end-to-end (Playwright)` | installs Chromium and runs the weekly flow; on a failure it uploads a report with a step-by-step browser trace |

The end-to-end job runs on Ubuntu 24.04 because Playwright 1.53 can't install Chromium on Ubuntu
26.04, which became `ubuntu-latest` in October 2026.
