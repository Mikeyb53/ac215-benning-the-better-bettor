# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

"The Better Bettor" — AC215/E115 (Fall 2026) course project. Predicts college football scores, compares
them with sportsbook lines, retrieves supporting stats and betting guidance from a vector DB, and has an
LLM write an analysis with a "betting coach" section. The root `README.md` is the milestone write-up
(currently Milestone 5); milestone evidence lives under `cfb-predictor/docs/milestone<N>/`.

## Repository layout

Three independent sub-projects, each with its own `pyproject.toml` + `uv.lock` (Python ≥3.11, managed with `uv`).
They do not import each other.

- **`cfb-predictor/`** — the main app: four Docker Compose services (below). This is what the milestone README documents.
- **`odds-pipeline/`** — scheduled ingestion of NCAAF odds (The Odds API) and scores into Cloud SQL Postgres.
  Runs on a GCE VM as one-shot containers launched by host systemd timers (`deploy/systemd/`); Compose
  only defines the `cloud-sql-proxy` plus `jobs`-profile services. Deployment details: `odds-pipeline/deploy/README.md`.
- **`market-intelligence/`** — separate Cloud Run service for injury-news intake: Gemini on Vertex AI extracts
  injury signals, Vertex AI RAG Engine for cited Q&A, Cloud Tasks for async processing, Google Identity
  allowlisted dashboard. Design doc: `docs/market-intelligence-mvp.md`.
- **`Sql/`** — Postgres schemas/migrations for the odds DB (`market_intel/`, `pipeline_ops/` observability tables).
- `docs/READMEMVP++.md`, `docs/Betting101.md` — longer-term vision (multi-agent system) and domain background.

## cfb-predictor architecture

Deterministic workflow driven by the orchestrator (not yet agentic):

| Compose service | Folder | Port | Role |
|---|---|---|---|
| orchestrator | `src/orchestrator/` | 8000 (host 8003) | FastAPI + static UI (`app/static/index.html`); runs `/predict` |
| etl-worker | `src/etl_worker/` | 8001 | Scrapes CFBD API → `complete_df.csv`, builds text chunks (`documents.py`), fetches odds (`odds.py`) |
| regression-service | `src/regression_service/` | 8002 | Loads `models/gradient_boosting_model.joblib`, predicts scores + Monte Carlo plot (base64 PNG) |
| vector-db | `src/vector_db/` | 6333 | Stock Qdrant `v1.12.4` image, no Python; data in `qdrant_data` volume |

`POST /predict` flow (`src/orchestrator/app/main.py`), calls go through `app/clients.py`:
1. If `refresh: true`: etl-worker `/ingest` → chunks embedded in-process with fastembed
   (`BAAI/bge-small-en-v1.5`, baked into the image) and upserted to Qdrant (`app/vectorstore.py`); betting guidance ingested too.
2. regression-service predict + etl-worker odds.
3. `app/betting.py` `analyze()` computes edge vs. the line; `guidance_topics()` picks which betting-guidance docs
   (`app/betting_guidance.py`, stored in the same collection as `type=betting_guidance`) to retrieve.
4. `vectorstore.search_team()` retrieves stats chunks filtered by team + season.
5. Prompt assembled in `app/prompt.py`; Anthropic Messages API call (model from `ANTHROPIC_MODEL`, default set in `docker-compose.yml`).

Weekly workflow (no LLM call), driven from the UI's top cards:
1. `POST /week` — etl-worker `/slate` (FBS-vs-FBS games + best line per game for the upcoming or given week; bowls and playoff are weeks 21+, one per seven days of CFBD's single postseason week, `POSTSEASON_BASE` in `odds.py` and `frontend/src/cards.ts`),
   regression-service `/predict_batch` (no plots), `analyze()` per game, then `rank_opportunities()` (one best bet
   per game, EV ≥ `MIN_EV`, moneylines beyond ±`ML_PRICE_LIMIT` skipped, "caution" games sorted last).
2. `POST /allocate` — `app/portfolio.py`: fractional Kelly stakes with per-bet and weekly caps, plus a seeded
   Monte Carlo summary of the week. Stateless; takes the `opportunities` list from `/week`.
3. `POST /lock` — `app/tracking.py` `build_plan()` snapshots every game's prediction/line plus the stakes
   (games already kicked off are dropped) and `app/storage.py` writes `weeks/<season>/week-NN/plan.json` write-once.
4. `POST /grade` / `GET /performance` — re-fetch `/slate` (final scores + closing lines), grade bets, closing-line
   value and model-vs-market error into `results.json`; season summary over all locked weeks.

`app/storage.py` uses the GCS bucket in `GCS_BUCKET` (VM) or the local `plans_data` volume when it's empty (laptop).
Calibration knobs live in `app/config.py`: `MARGIN_SD`, `HOME_FIELD_PTS` (the regression has no home/away feature),
`MODEL_WEIGHT` (blend with the no-vig market probability), `SPREAD_PRICE`. `CALIBRATION_PATH` (Cloud Run) overrides the
first two from the pipeline's `calibration.json`; `MODEL_WEIGHT` stays 0.5 and a calibrated weight of 0 sets `PAPER_MODE`
(a UI banner, via `GET /status`), so picks stay on as a tracked experiment.

Cloud Run (`docs/cloud_run_deployment.md`, `scripts/setup_cloud_run.sh`, `scripts/deploy_cloud_run.sh`): services
`bettor-orchestrator` (public; `ACCESS_CODE` guards `/predict`, `/week`, `/lock`, `/grade`), `bettor-etl` and
`bettor-regression` (private; `SERVICE_AUTH=true` sends ID tokens). `cfb_data` becomes bucket `bettor-project-app-data`
mounted at `/app/data`; the regression loads `production/model.joblib` from the ML bucket (`MODEL_DIR`, `MODEL_FILE`).
Monitoring (`docs/monitoring.md`, `scripts/setup_monitoring.sh`, `monitoring/dashboard.json`): with `LOG_FORMAT=json`
each service's `cloud_logging.py` (one copy per service) writes JSON log lines, and `cloud_logging.event(log, name, ...)`
adds `jsonPayload.event` plus fields that the log-based metrics and alerts count. Keep event names in sync with the
metric filters in `setup_monitoring.sh`. All CFBD calls in the ETL go through `cfbd.py` (60 s timeout, retries).
An empty `QDRANT_URL` embeds Qdrant in the orchestrator, restored from `vector-store/snapshot.json` in the plans
store, which is why the orchestrator runs with `--max-instances=1`.
GKE (`docs/gke_deployment.md`, Pulumi program `deployment/gke/bettor_stack.py`, `scripts/setup_gke.sh`,
`scripts/deploy_gke.sh [destroy]`, `scripts/gke_shell.sh`; all run in the `deployment/Dockerfile` container): Autopilot
cluster `bettor-cluster`, namespace `bettor`, Qdrant as a StatefulSet, HPAs on orchestrator/regression/web, `web` the
only LoadBalancer. Not left running (about $5–6 a day); destroy it after demos. Probes allow `PROBE_TIMEOUT` (5 s)
because a busy orchestrator answers `/health` slowly. Load test: `loadtest/locustfile.py`. Merges to `main` deploy to
Cloud Run (`cfb-predictor-deploy.yml`, Workload Identity Federation as `bettor-deployer`) and to GKE only while the
repo variable `GKE_ENABLED` is `true`.

Key details:
- etl-worker and regression-service share the `cfb_data` volume: ETL writes `complete_df.csv`, regression reads it (`DATA_PATH`).
- Chunk IDs are deterministic (`season:team:summary`, `season:team:game:<id>`) so re-ingestion overwrites rather than duplicates.
- Qdrant collection name: `COLLECTION` in `src/orchestrator/app/config.py`. Keep `qdrant-client` on the 1.12.x series to match the server image.
- `cfb-predictor/training/` holds the original training notebook and the static 2018–2025 `complete_df.csv`
  (12,257 team-games); that CSV is training data, not the pipeline's runtime CSV.
- `src/model_training/` is the reproducible trainer and Vertex AI Pipeline (Milestone 3), not part of Docker Compose.
  Steps, each a script run from one image: `prepare.py` (validate training CSV, fetch the backtest season's games
  and lines from CFBD) → `train.py` (W&B project `better-bettor`) → `backtest.py` (replays a held-out season with
  only earlier weeks' stats, calibrates `HOME_FIELD_PTS`/`MARGIN_SD`/`MODEL_WEIGHT` into `calibration.json`) →
  `evaluate.py` (promotes to `gs://bettor-project-ml/production/` if checks pass, archiving the old files).
  `pipeline.py` (KFP, `pipeline` dependency group) defines and submits it; `scripts/run_pipeline.sh` builds the
  image and submits, `scripts/train_vertex.sh` runs training alone as a custom job, `scripts/setup_gcp.sh` is the
  rerunnable setup (service account `bettor-trainer`, secrets `wandb-api-key` and `cfbd-api-key`).
  Keep in sync (tests check where they can): `EXCLUDE_COLS`, the scikit-learn 1.6.1 pin and the sampling in
  `backtest.sample_inputs` with `src/regression_service/predictor.py`; `backtest.CURRENT` and the betting
  constants with `orchestrator/app/config.py` and `betting.py`; the line choice with `etl_worker/odds.py`.
  The 2025 backtest found no edge over the closing line (calibrated model weight 0).
  Automated retraining (`.github/workflows/cfb-predictor-retrain.yml`, `docs/retraining.md`): weekly Sep–Jan
  and on demand; ETL `/refresh`, then the pipeline with `--recent-team-games-uri` (the app's complete_df.csv)
  and the current season held out; `evaluate.py` scores production on the same held-out data (champion vs
  challenger); on promotion the workflow sets `MODEL_RELEASE` on bettor-regression and bettor-orchestrator
  to start new revisions, since both read the production files once at start-up.
- Team names must match CFBD spelling exactly.

## Commands

### cfb-predictor (run from `cfb-predictor/`)
```bash
cp .env.example .env              # set ANTHROPIC_API_KEY and CFBD_API_KEY
docker compose up --build -d
# First run (empty Qdrant) needs refresh=true:
curl -s -X POST localhost:8003/predict -H "Content-Type: application/json" \
  -d '{"home_team": "Ohio State", "away_team": "Michigan", "season": 2026, "refresh": true}'
docker compose exec -T orchestrator python -m app.retrieval_demo --team "Ohio State" --season 2026
docker compose down -v            # -v wipes the Qdrant and CSV volumes
```
UI at http://localhost:8003/, Qdrant dashboard at http://localhost:6333/dashboard.

Tests (unittest; external APIs, model, vector search and LLM are mocked) — from each of
`src/etl_worker`, `src/orchestrator`, `src/regression_service`:
```bash
uv run --frozen python -m unittest discover -s tests
uv run --frozen python -m unittest tests.test_service.OrchestratorServiceTests.test_health   # single test
```
Qdrant smoke test (PowerShell, from `cfb-predictor/`): `./src/vector_db/tests/smoke.ps1`.

Trainer and pipeline (from `src/model_training`; `--group pipeline` adds the KFP tests):
```bash
uv run --frozen --group pipeline python -m unittest discover -s tests
uv run --frozen python train.py --data-uri ../../training/complete_df.csv --output-dir outputs --wandb-mode disabled
CFBD_API_KEY=... uv run --frozen python prepare.py --team-games-uri ../../training/complete_df.csv --output-dir prepared
uv run --frozen python backtest.py --team-games-uri prepared/team_games.csv --games-uri prepared/games.csv \
  --model-dir outputs --output-dir backtest --wandb-mode disabled      # ~90 s
bash scripts/run_pipeline.sh --no-promote      # full Vertex AI Pipeline as a dry run
bash scripts/train_vertex.sh --model rf --n-estimators 200     # training alone as a custom job
```
On Windows, deep paths can break the venv (missing sklearn modules); set `UV_PROJECT_ENVIRONMENT` to a short path.

### market-intelligence (run from `market-intelligence/`)
```bash
uv sync --extra test
uv run pytest
uv run pytest tests/test_qa.py::test_name     # single test
uv run uvicorn market_intelligence.main:app --reload
```
Tests use fakes for all Google Cloud services. Use ADC for credentials; never bake keys or `.env` into images.

### odds-pipeline (run from `odds-pipeline/`)
```bash
uv run python -m unittest discover -s tests
uv run python -m unittest tests.test_odds_ingestion     # single module
```

Postgres integration tests in both `odds-pipeline` and `market-intelligence` (`test_pipeline_postgres.py`) are
skipped unless `PIPELINE_TEST_DATABASE_URL` points at a disposable PostgreSQL database.

## Environment notes

- Primary dev machine is Windows; the app runs in Docker and is deployed on GCE VM `bettor-vm`
  (project `bettor-project`, zone `us-central1-a`, Ubuntu 22.04), reached via SSH tunnel with no public ports.
  Run the tunnel from Windows, not from the VM; PowerShell strips a bare `--`, so use
  `gcloud compute ssh bettor-vm --zone=us-central1-a --project=bettor-project --ssh-flag="-L 8000:localhost:8003"` (Compose publishes the orchestrator on host port 8003; open localhost:8000 on the laptop).
- On the VM, gcloud runs as service account `bettor-vm@bettor-project.iam.gserviceaccount.com`, which only has
  `roles/storage.objectAdmin` on bucket `gs://bettor-project-weekly-plans` (it can't list VMs or projects).
  The VM pulls code from the fork with a read-only GitHub deploy key. Set `GCS_BUCKET` only in the VM's `.env`.
- On Windows, the regression and orchestrator tests need `uv run --python 3.12 --frozen ...` (scikit-learn 1.6.1
  has no wheels for newer Pythons). In Git Bash, prefix container paths with `MSYS_NO_PATHCONV=1` (or use `//app/...`)
  in `docker compose exec` commands, or Git Bash rewrites `/app/...` into a Windows path.
- Remotes: `origin` is Michael's fork (`Mikeyb53/...`); `team` is the shared team repo (`leewaylee365/...`)
  where milestone branches (e.g. `team/milestone2`) live.
