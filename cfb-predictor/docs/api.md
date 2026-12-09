# API documentation and tests

The app is three FastAPI services. Each one publishes its own OpenAPI documentation, generated
from the code, so the docs can't drift from what the service actually accepts.

| Service | Who can call it | Interactive docs | OpenAPI JSON |
|---|---|---|---|
| Orchestrator (`bettor-orchestrator`) | Public; the web page uses it | [`/docs`](https://bettor-orchestrator-541963950064.us-central1.run.app/docs) (Swagger UI), [`/redoc`](https://bettor-orchestrator-541963950064.us-central1.run.app/redoc) | `/openapi.json` |
| ETL worker (`bettor-etl`) | Only the orchestrator's service account | Through `gcloud run services proxy` (below) | `/openapi.json` |
| Regression service (`bettor-regression`) | Only the orchestrator's service account | Through `gcloud run services proxy` (below) | `/openapi.json` |

Locally (`docker compose up`), the docs are at http://localhost:8003/docs (the orchestrator), http://localhost:8001/docs
and http://localhost:8002/docs.

## The public API (orchestrator)

Base URL: `https://bettor-orchestrator-541963950064.us-central1.run.app`

| Method and path | Tag | Access code | What it does |
|---|---|---|---|
| `GET /health` | Service | No | Liveness check, used by the uptime check |
| `GET /status` | Service | No | Whether a code is needed, paper mode, and the calibration in use |
| `GET /team-colors?season=2026` | Service | No | FBS primary and alternate colors for generic helmet icons; returns 502 if the catalog is unavailable |
| `POST /predict` | Matchup | Yes | One game: prediction, line comparison, retrieved stats and an LLM analysis |
| `POST /week` | Weekly plan | Yes | Every FBS-vs-FBS game in a week, with the betting math and ranked opportunities |
| `POST /allocate` | Weekly plan | No | Fractional Kelly stakes for the week's opportunities (stateless) |
| `POST /lock` | Weekly plan | Yes | Saves the week's plan, write-once, before kickoff |
| `POST /grade` | Tracking | Yes | Grades locked weeks against final scores and closing lines |
| `GET /performance` | Tracking | No | The season record so far (reads only) |

**Access code.** `/predict`, `/week`, `/lock` and `/grade` call the LLM, call CFBD or write data, so on
Cloud Run they need the `X-Access-Code` header. In Swagger UI, click **Authorize**, enter the code,
and every "Try it out" request sends it. The code is in Secret Manager (`app-access-code`) and is
shared with course staff alongside the URL.

**Errors.** Every error comes back as JSON with a `detail` field:

| Status | Meaning |
|---|---|
| 401 | Missing or wrong access code |
| 404 | Unknown team (from the ETL or regression service), or no lines for the game |
| 409 | `POST /lock` for a week that is already locked |
| 422 | The request body failed validation; `detail` names the field (for example a negative bankroll) |
| 502 | The ETL or regression service, CFBD behind it, or the plans bucket failed. Each one is logged as an `upstream_error` event ([monitoring.md](monitoring.md)) |

### Example: the weekly flow with curl

```bash
APP=https://bettor-orchestrator-541963950064.us-central1.run.app
read -rsp "Access code: " CODE; echo

curl -s "$APP/status"

# Predict next week's games (about 30 s), keeping the response for the next steps
curl -s -X POST "$APP/week" -H "X-Access-Code: $CODE" -H "Content-Type: application/json" \
  -d '{"season": 2026}' > week.json

# Suggest stakes for a $1,000 bankroll (no code needed; nothing is saved)
python3 -c "import json; w = json.load(open('week.json')); print(json.dumps({'bankroll': 1000, 'opportunities': w['opportunities']}))" \
  | curl -s -X POST "$APP/allocate" -H "Content-Type: application/json" -d @- > allocation.json

# One game with the LLM analysis
curl -s -X POST "$APP/predict" -H "X-Access-Code: $CODE" -H "Content-Type: application/json" \
  -d '{"home_team": "Ohio State", "away_team": "Michigan", "season": 2026}' | python3 -m json.tool | head -40

# The season record
curl -s "$APP/performance?season=2026"
```

Locking (`POST /lock` with `{"week": <week.json>, "allocation": <allocation.json>}`) can only be done
once per week, so it's left out of the example.

## The private services

The ETL worker (`/health`, `/ingest`, `/refresh`, `/odds`, `/slate`) and the regression service
(`/health`, `/predict`, `/predict_batch`) reject calls without an ID token from an allowed account.
To browse their docs on Cloud Run, open an authenticated proxy as yourself (a project owner can
invoke them) and use the local URL it prints:

```bash
gcloud run services proxy bettor-etl --project=bettor-project --region=us-central1 --port=8001
# then open http://localhost:8001/docs ; Ctrl+C to stop
gcloud run services proxy bettor-regression --project=bettor-project --region=us-central1 --port=8002
```

## Tests

Every service has a `unittest` suite. CFBD, the Anthropic API, Google Cloud, W&B, the model and
vector search are mocked or replaced with small fakes, so the tests run offline in a few seconds
and need no keys.

| Suite (`src/...`) | Tests | What they cover |
|---|---|---|
| `orchestrator` | 35 | Endpoints over HTTP (`/predict`, `/week`, `/allocate`, `/lock` then `/grade`), the access code, the published OpenAPI contract (`tests/test_api_docs.py`), betting math, Kelly stakes, write-once storage, grading, ID-token auth, the embedded vector store's snapshot, structured logs |
| `etl_worker` | 16 | `/ingest`, `/odds` and `/slate` success and error mapping (404, 502), the upcoming-week logic, CFBD retries and timeouts |
| `regression_service` | 6 | `/predict` and `/predict_batch`, unknown teams and seasons, missing data |
| `model_training` | 36 | Data preparation, training, the backtest and calibration, promotion checks, and the compiled Vertex AI pipeline |

`tests/test_api_docs.py` checks the documentation itself: every endpoint is listed with a tag,
summary and description; every request field is described; the four guarded endpoints declare the
`X-Access-Code` scheme and their 401 and 502 responses; the header unlocks a guarded endpoint over
HTTP; and an invalid body gets a 422 naming the field.

Run a suite from its folder (on Windows, see the venv note in `CLAUDE.md`):

```bash
cd src/orchestrator && uv run --python 3.12 --frozen python -m unittest discover -s tests -v
cd src/model_training && uv run --python 3.12 --frozen --group pipeline python -m unittest discover -s tests -v
```

**Continuous integration.** `.github/workflows/cfb-predictor-tests.yml` runs the four suites in
parallel on GitHub Actions for every push and pull request that touches `cfb-predictor/`.

**Against the deployed app.** `scripts/deploy_cloud_run.sh` finishes by calling `/health` and
`/status` on the new revision, and the uptime check calls `/health` every 15 minutes
([monitoring.md](monitoring.md)).
