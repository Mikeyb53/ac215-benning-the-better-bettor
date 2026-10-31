## The Better Bettor
# Milestone 2: Containerized Pipeline, RAG, and App Skeleton

Course: AC215/E115  |  Fall 2026

Team: Liwei Li   |  Dilzafer Singh  |  Michael Benning

The "Better Bettor" is a containerized pipeline that predicts college football scores based on the most recent statistical data, compares them with real-time online sportsbook
lines, retrieves the key supporting stats from a vector database, and produces a written analysis with a
"betting coach" section.

Wagering on collegiate and professional sports has exploded.  According to the [NCAA](https://www.ncaa.org/media-center-ncaa-releases-sports-wagering-survey-data/), 58% of 18–22-year-olds have engaged in at least one sports betting activity, and on college campuses, over 67% of students are bettors.  In 2024, over [$10 billion](https://www.collegefootballpoll.com/news/why-betting-on-college-football-has-become-more-popular-than-ever-before/) was wagered on college football alone.

## 1. Architecture

```mermaid
flowchart LR
  UI[Browser UI] --> ORCH[orchestrator :8000]
  ORCH -->|/ingest, /odds| ETL[etl-worker :8001]
  ORCH -->|predict| REG[regression-service :8002]
  ORCH -->|upsert, search| QD[(vector-db: Qdrant :6333)]
  ORCH -->|narrative| LLM[Anthropic API]
  ETL -->|stats and lines| CFBD[collegefootballdata.com API]
  ETL -->|complete_df.csv, data_version.json| VOL[(cfb_data volume)]
  VOL --> REG
```

| Service (compose name) | Folder | Role | Port |
|---|---|---|---|
| orchestrator | `src/orchestrator/` | FastAPI app and UI. Coordinates ETL, regression, retrieval, and the LLM call | 8000 |
| etl-worker | `src/etl_worker/` | Scrapes CFBD, writes `complete_df.csv`, builds text chunks, fetches betting lines | 8001 |
| regression-service | `src/regression_service/` | Serves score predictions and the Monte Carlo plot | 8002 |
| vector-db | `src/vector_db/` | Official Qdrant image (pinned `v1.12.4`), data kept in the `qdrant_data` volume | 6333 |

Each Python service has its own `Dockerfile`, `pyproject.toml`, and `uv.lock` (dependencies managed
with `uv`, installed with `uv sync --frozen`). `vector_db` has no Python code, so it has no
`pyproject.toml`; its only dependency is the pinned Docker image.

The orchestrator image installs `build-essential` to compile Fastembed's
`pystemmer` dependency on platforms without a compatible wheel, including
Linux ARM64. No host compiler installation is required.

## 2. Virtual environment setup (Google Cloud VM)

- Compute Engine instance: e2-standard-2 (2 vCPUs, 8 GB Memory), Ubuntu 2204, 30 GB disk: ![gcp VM](./images/gcp_vm_snap.png)
- Install Docker: `curl -fsSL https://get.docker.com | sudo sh`, then `sudo usermod -aG docker $USER`
  and reconnect
- Firewall: no public ports opened; the app is reached through an SSH tunnel
  (`gcloud compute ssh VM_NAME -- -L 8000:localhost:8000`)
- Screenshot of the running instance: ![Running VM](./images/Picture1.png)


## 3. Run it (quickstart)

Requirements: Docker with Compose, a collegefootballdata.com API key, an Anthropic API key.

```bash
git clone https://github.com/leewaylee365/ac215-benning-the-better-bettor.git
cd ac215-benning-the-better-bettor/cfb-predictor
cp .env.example .env            # then edit .env and add ANTHROPIC_API_KEY and CFBD_API_KEY
docker compose up --build -d    # builds and starts all four containers

# First run only: load stats and betting guidance into the empty vector database
curl -s -X POST localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"home_team": "Ohio State", "away_team": "Michigan", "season": 2026, "refresh": true}' | head -c 500
```

Then open `http://localhost:8000/` for the UI. Later runs do not need `"refresh": true`; the
Qdrant data persists in a Docker volume (do not use `docker compose down -v` unless you want to
erase it). Use CFBD team names (for example "Ohio State").


## 4. Data and Version Tracking

Each `/ingest` call rescrapes regression model features for the current season (merged and parsed as dataframe `complete_df`) and fingerprints the result as `cfbd-<season>-<hash>`.
The fingerprint is appended to `data_manifest.jsonl`, written to `data_version.json` next to
`complete_df.csv` on the shared volume `cfb_data`, and stamped as `data_version` on every chunk
stored in Qdrant.

| Container | Data used | Version identifier |
|---|---|---|
| etl-worker | Live CFBD API, current season | `cfbd-<season>-<hash>` (returned by `/ingest`, logged, in the manifest) |
| regression-service | `complete_df.csv` (read-only volume) and a trained model input file | `data_version.json`; model: `gradient_boosting_model.joblib`, training date: 8 October 2026, scikit-learn 1.6.1 |
| vector-db | Stats chunks and 15 betting-guidance documents | `data_version` in each stats chunk; guidance versioned in git (`betting_guidance.py`) |
| orchestrator | Embedding model and LLM | `BAAI/bge-small-en-v1.5`; LLM: *claude-sonnet-5-5* |

Latest snapshot used for the sample outputs: ![Data version](./images/data_version_snap.png)


## 5. RAG pipeline

**Data collection.** `src/etl_worker/etl.py` scrapes current season stats from the [CFBD API](www.collegefootballdata.com) merges, and parses them
into `complete_df.csv`.

CFBD downloads use a 5-second connection timeout and a 30-second read timeout.
A failed download stops ingestion before merging or replacing the dataset;
it is not treated as an empty table. If the first refresh times out, retry
with "Refresh data first" selected after checking the ETL worker logs.

**Chunking** (`src/etl_worker/documents.py`). The data is tabular, so each team's rows are converted
into short, self-contained text chunks using templates. Per team and season: one season summary
(ten offensive and defensive metrics with conference ranks (e.g., Big Ten, Southeastern Conference, etc.)) and one chunk for each of the three most
recent games. Chunks are a few hundred characters, well under the embedding model's token limit.
IDs are deterministic (`season:team:summary`, `season:team:game:<id>`), so re-ingestion overwrites
instead of duplicating. Metadata: `team`, `season`, `type`, `week`, `data_version`.

**Vectorization** (`src/orchestrator/app/vectorstore.py`). Chunks are embedded in-process with
fastembed (`BAAI/bge-small-en-v1.5`, baked into the image at build time).

**Vector database.** Qdrant stores the vectors and metadata. `upsert_documents` writes chunks;
`search_team` retrieves by semantic similarity filtered on team and season.

**Betting-guidance knowledge base.** 15 short original documents on odds, expected value, bankroll
management, variance, and responsible gambling (`src/orchestrator/app/betting_guidance.py`), stored
in the same collection (`type=betting_guidance`). Rules in `guidance_topics()` choose which topics
to retrieve based on the size of the model's edge.

**Retrieval example.** Run:

```bash
docker compose exec -T orchestrator python -m app.retrieval_demo --team "Ohio State" --season 2026
```

Saved output: `logs/retrieval_example.txt`. 

## 6. Service tests

From each Python service directory, run `uv run --frozen python -m unittest discover -s tests`:

- `src/etl_worker`
- `src/orchestrator`
- `src/regression_service`

These unit tests mock external APIs, model inference, vector search, and the LLM. To smoke-test
Qdrant API availability and persistence across a container restart, run
`./src/vector_db/tests/smoke.ps1` from the project root in PowerShell. The smoke test uses a
temporary Compose project and removes only its own container and volume when it finishes.

INPUT
  query:  offense defense scoring efficiency recent form strength of schedule
  filter: team=Ohio State, season=2026
  top-k:  5

VECTOR DATABASE
  collection:      cfb_stats
  points stored:   23
  embedding model: BAAI/bge-small-en-v1.5

QUERY EMBEDDING
  {'dimensions': 384, 'first_5_values': [-0.0632, -0.0429, 0.0361, -0.0517, 0.0388]}


OUTPUT: RETRIEVED CONTEXT (4 chunks)
  [1] score=0.7685  metadata={'document': 'Week 5, Ohio State vs Iowa: scored 31, allowed 14. Offense: PPA 0.20, success rate 48.6%, explosiveness 1.21. Defense allowed: PPA -0.09, success rate 40.7%, explosiveness 1.10.', 'team': 'Ohio State', 'season': 2026, 'week': 5, 'type': 'game'}
      Week 5, Ohio State vs Iowa: scored 31, allowed 14. Offense: PPA 0.20, success rate 48.6%, explosiveness 1.21. Defense allowed: PPA -0.09, success rate 40.7%, explosiveness 1.10.
  [2] score=0.7674  metadata={'document': 'Week 7, Ohio State vs Indiana: scored 19, allowed 15. Offense: PPA 0.05, success rate 37.7%, explosiveness 1.41. Defense allowed: PPA 0.01, success rate 36.6%, explosiveness 1.33.', 'team': 'Ohio State', 'season': 2026, 'week': 7, 'type': 'game'}
      Week 7, Ohio State vs Indiana: scored 19, allowed 15. Offense: PPA 0.05, success rate 37.7%, explosiveness 1.41. Defense allowed: PPA 0.01, success rate 36.6%, explosiveness 1.33.
  [3] score=0.766  metadata={'document': '2026 season-to-date for Ohio State (7 games played): offensive PPA per play 0.27 (rank 19 of 138); offensive success rate 49.1% (rank 18 of 138); offensive explosiveness 1.31 (rank 35 of 138); rushing PPA per play 0.09 (rank 69 of 138); passing PPA per play 0.50 (rank 12 of 138); defensive PPA allowed per play -0.11 (rank 9 of 138); opponent success rate allowed 33.6% (rank 14 of 138); explosiveness allowed 1.14 (rank 30 of 138); points scored per game 39.3 (rank 12 of 138); points allowed per game 13.4 (rank 4 of 138). Rank 1 is best; for defensive metrics, lower values are better. PPA = predicted points added.', 'team': 'Ohio State', 'season': 2026, 'type': 'season_summary'}
      2026 season-to-date for Ohio State (7 games played): offensive PPA per play 0.27 (rank 19 of 138); offensive success rate 49.1% (rank 18 of 138); offensive explosiveness 1.31 (rank 35 of 138); rushing PPA per play 0.09 (rank 69 of 138); passing PPA per play 0.50 (rank 12 of 138); defensive PPA allowed per play -0.11 (rank 9 of 138); opponent success rate allowed 33.6% (rank 14 of 138); explosivene ...
  [4] score=0.7657  metadata={'document': 'Week 6, Ohio State vs Maryland: scored 45, allowed 16. Offense: PPA 0.12, success rate 48.6%, explosiveness 1.17. Defense allowed: PPA -0.24, success rate 23.2%, explosiveness 0.86.', 'team': 'Ohio State', 'season': 2026, 'week': 6, 'type': 'game'}
      Week 6, Ohio State vs Maryland: scored 45, allowed 16. Offense: PPA 0.12, success rate 48.6%, explosiveness 1.17. Defense allowed: PPA -0.24, success rate 23.2%, explosiveness 0.86.

CONTEXT AS INSERTED INTO THE LLM PROMPT
- Week 5, Ohio State vs Iowa: scored 31, allowed 14. Offense: PPA 0.20, success rate 48.6%, explosiveness 1.21. Defense allowed: PPA -0.09, success rate 40.7%, explosiveness 1.10.
- Week 7, Ohio State vs Indiana: scored 19, allowed 15. Offense: PPA 0.05, success rate 37.7%, explosiveness 1.41. Defense allowed: PPA 0.01, success rate 36.6%, explosiveness 1.33.
- 2026 season-to-date for Ohio State (7 games played): offensive PPA per play 0.27 (rank 19 of 138); offensive success rate 49.1% (rank 18 of 138); offensive explosiveness 1.31 (rank 35 of 138); rushing PPA per play 0.09 (rank 69 of 138); passing PPA per play 0.50 (rank 12 of 138); defensive PPA allowed per play -0.11 (rank 9 of 138); opponent success rate allowed 33.6% (rank 14 of 138); explosiveness allowed 1.14 (rank 30 of 138); points scored per game 39.3 (rank 12 of 138); points allowed per game 13.4 (rank 4 of 138). Rank 1 is best; for defensive metrics, lower values are better. PPA = predicted points added.
- Week 6, Ohio State vs Maryland: scored 45, allowed 16. Offense: PPA 0.12, success rate 48.6%, explosiveness 1.17. Defense allowed: PPA -0.24, success rate 23.2%, explosiveness 0.86.

CHECK: identical to what /predict retrieves via search_team(): True

## 6. End-to-End Evidence

- Compose log of a full run: `logs/pipeline_run.log` (**sampled for brevity!**)

etl-worker-1          | 2026-10-18T22:14:04.041683909Z INFO:     Started server process [1]
etl-worker-1          | 2026-10-18T22:14:04.043407635Z INFO:     Application startup complete.

regression-service-1  | 2026-10-18T21:42:07.391671143Z INFO:     Started server process [1]
regression-service-1  | 2026-10-18T21:42:07.393204982Z INFO:     Application startup complete.
regression-service-1  | 2026-10-18T21:42:07.399369836Z INFO:     Uvicorn running on http://0.0.0.0:8002 (Press CTRL+C to quit)
regression-service-1  | 2026-10-18T21:43:31.726488457Z INFO:regression:loaded 898 rows from /app/data/complete_df.csv
regression-service-1  | 2026-10-18T21:43:32.247519993Z Gradient Boosted Model Loaded Successfully...

etl-worker-1          | 2026-10-18T22:14:04.044129002Z INFO:     Uvicorn running on http://0.0.0.0:8001 (Press CTRL+C to quit)
etl-worker-1          | 2026-10-18T22:14:33.855546034Z CFBD Table 1 Successfully Downloaded
etl-worker-1          | 2026-10-18T22:14:34.605032316Z CFBD Table 2 Successfully Downloaded
etl-worker-1          | 2026-10-18T22:14:36.336403256Z DataFrames Successfully Merged
etl-worker-1          | 2026-10-18T22:14:36.376587525Z ETL sync completed and written to /app/data/complete_df.csv.

regression-service-1  | 2026-10-18T21:43:32.607037159Z INFO:     172.20.0.5:44338 - "POST /predict HTTP/1.1" 200 OK

vector-db-1           | 2026-10-18T21:42:03.414244201Z  / _` |/ _` | '__/ _` | '_ \| __| 
vector-db-1           | 2026-10-18T21:42:03.414245342Z | (_| | (_| | | | (_| | | | | |_  
vector-db-1           | 2026-10-18T21:42:03.414246067Z  \__, |\__,_|_|  \__,_|_| |_|\__| 
orchestrator-1        | 2026-10-19T00:40:46.854197629Z INFO:     Started server process [1]
etl-worker-1          | 2026-10-18T22:14:36.417637601Z INFO:etl_worker:data version cfbd-2026-298ba7f0 (898 rows)
etl-worker-1          | 2026-10-18T22:14:36.419474470Z INFO:     172.20.0.5:50586 - "POST /ingest HTTP/1.1" 200 OK
etl-worker-1          | 2026-10-18T22:14:37.904450376Z INFO:     172.20.0.5:48944 - "GET /odds?home=Ohio+State&away=Michigan&season=2026 HTTP/1.1" 200 OK

orchestrator-1        | 2026-10-19T00:40:46.854558199Z INFO:     Application startup complete.
orchestrator-1        | 2026-10-19T00:40:46.857229768Z INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
orchestrator-1        | 2026-10-19T00:41:06.347216925Z INFO:     172.20.0.1:51982 - "GET /health HTTP/1.1" 200 OK
orchestrator-1        | 2026-10-19T00:41:26.817655245Z INFO:     172.20.0.1:46324 - "GET / HTTP/1.1" 200 OK
orchestrator-1        | 2026-10-19T13:58:33.355267598Z INFO:httpx:HTTP Request: POST http://etl-worker:8001/ingest "HTTP/1.1 200 OK"

regression-service-1  | 2026-10-18T22:14:37.239214829Z Prediction Distribution Generated: Ohio State
regression-service-1  | 2026-10-18T22:14:37.297927858Z Gradient Boosted Model Loaded Successfully...
regression-service-1  | 2026-10-18T22:14:37.300561051Z Prediction Distribution Generated: Michigan
regression-service-1  | 2026-10-18T22:14:37.633920629Z INFO:     172.20.0.5:39154 - "POST /predict HTTP/1.1" 200 OK
orchestrator-1        | 2026-10-19T13:58:33.396497482Z INFO:httpx:HTTP Request: GET http://vector-db:6333/collections/cfb_stats "HTTP/1.1 200 OK"
orchestrator-1        | 2026-10-19T13:58:34.282056222Z INFO:httpx:HTTP Request: PUT http://vector-db:6333/collections/cfb_stats/points?wait=true "HTTP/1.1 200 OK"
orchestrator-1        | 2026-10-19T13:58:34.284557341Z INFO:httpx:HTTP Request: GET http://vector-db:6333/collections/cfb_stats "HTTP/1.1 200 OK"

vector-db-1           | 2026-10-18T21:42:03.418761938Z 2026-10-18T21:42:03.418615Z  INFO actix_server::server: Actix runtime found; starting in Actix runtime
vector-db-1           | 2026-10-18T21:42:03.421684622Z 2026-10-18T21:42:03.421408Z  INFO qdrant::tonic: Qdrant gRPC listening on 6334    

orchestrator-1        | 2026-10-19T13:58:34.783962915Z INFO:orchestrator:ingested 8 documents
orchestrator-1        | 2026-10-19T13:58:35.459575710Z INFO:httpx:HTTP Request: POST http://regression-service:8002/predict "HTTP/1.1 200 OK"

orchestrator-1        | 2026-10-19T13:58:35.925626823Z INFO:httpx:HTTP Request: POST http://vector-db:6333/collections/cfb_stats/points/scroll "HTTP/1.1 200 OK"
orchestrator-1        | 2026-10-19T13:58:35.966203338Z INFO:httpx:HTTP Request: POST http://vector-db:6333/collections/cfb_stats/points/search "HTTP/1.1 200 OK"
orchestrator-1        | 2026-10-19T13:58:36.035482143Z INFO:httpx:HTTP Request: POST http://vector-db:6333/collections/cfb_stats/points/search "HTTP/1.1 200 OK"
orchestrator-1        | 2026-10-19T13:58:49.833520602Z INFO:httpx2:HTTP Request: POST https://api.anthropic.com/v1/messages "HTTP/1.1 200 OK"
orchestrator-1        | 2026-10-19T13:58:49.928645297Z INFO:     172.20.0.1:43344 - "POST /predict HTTP/1.1" 200 OK


- Sample input: `milestone2/logs/request.json`

```json
{
  "home_team": "Ohio State",
  "away_team": "Michigan",
  "season": 2026,
  "refresh": true
}
```

- Sample outputs: `milestone2/logs/response.json`
```json
{"predicted_score":
  {"Ohio State":26.965104316751898,"Michigan":22.166663560825924},
    "odds":
    {"provider":"DraftKings","as_of":"2026-10-19T13:58:35+00:00","home_spread":-13.5,"formatted_spread":"Ohio State -13.5","home_moneyline":-575,"away_moneyline":425,"over_under":46.5,"game_start":"2026-11-28T17:00:00.000Z","game_id":401858540},
    "betting_analysis":
    {"predicted_margin_home":4.8,"predicted_total":49.1,"spread":{"home_spread":-13.5,"edge_points":8.7,"pick":"Michigan"},"model_home_win_prob":0.897,"moneyline":{"market_home_win_prob_no_vig":0.817,"market_away_win_prob_no_vig":0.183,"pick":"Ohio State","expected_value_per_$1":0.053}
    },
"narrative":"**1. Prediction narrative**\n\nThe model projects Ohio State 27.0, Michigan 22.2, a 4.8-point home margin and a 49.1-point total. The gap comes mostly from the offenses.\n\n- **Ohio State offense:** PPA per play is 0.27 (19th of 138), success rate is 49.1% (18th), and passing PPA is 0.50 (12th). The team averages 39.3 points per game (12th).\n- **Michigan offense:** PPA per play is 0.08 (97th), success rate is 41.3% (84th), and passing PPA is 0.12 (102nd). The team averages 22.7 points per game (105th).\n- **Defenses:** These are close to even. Both allow -0.11 PPA per play (Ohio State 9th, Michigan 8th). Ohio State allows 13.4 points per game (4th) and Michigan allows 16.2 (12th).\n- **Recent form:** Ohio State scored only 19 against Indiana in Week 7 (offensive PPA 0.05). Michigan managed 21 against Penn State and 14 against Minnesota.\n\nThe projected score looks conservative for Ohio State, whose 27.0 is well below its 39.3 per-game average. It looks generous to Michigan, whose 22.2 is close to its own average despite a weak offense.\n\n

**2. Market comparison**\n\n- **Spread:** The market has Ohio State -13.5, but the model's margin is only 4.8. That is an 8.7-point gap, which makes Michigan +13.5 the model's spread side.\n- **Moneyline:** The no-vig market probability is 81.7% for Ohio State and 18.3% for Michigan. The model gives Ohio State 89.7%, so it likes Ohio State to win outright, with an expected value of +0.053 per $1.\n\nThe two signals conflict. The spread view says Ohio State is overpriced, while the moneyline view says Ohio State is underpriced. A 4.8-point projected margin also doesn't naturally imply a 89.7% win probability, so the win-probability output looks inconsistent with the predicted score. I'd treat the moneyline edge with extra suspicion.\n\n

**3. Betting opportunity**\n\n- **Spread:** The 8.7-point edge is large on paper, but that size is itself a warning. It more likely reflects model error than a market mistake. The model's projection is also pulled well below Ohio State's scoring output.\n- **Moneyline:** The +0.053 per $1 edge is small and depends on a win probability that doesn't match the model's own margin.\n- **Risks:**\n  - The model is a student project and hasn't been shown to beat the market.\n  - The samples are small (7 games for Ohio State, 6 for Michigan).\n  - Rivalry games can be volatile.\n  - The spread and moneyline signals contradict each other.\n\nConfidence is low. Passing is a reasonable outcome here.\n\n

**4. Betting coach**\n\nA model that disagrees with the market by 8.7 points usually means the model is missing something, not that the market is wrong, because sportsbook lines already reflect a lot of information. A small positive expected value like +0.053 per $1 can disappear with a slightly different win probability, and the sportsbook's vig (its built-in margin) is why the market probabilities must be adjusted before comparing them. Even a genuine edge would play out over many bets, and any single game can easily go the other way. Only risk money you can afford to lose, and remember that not betting is always an option.\n\n
*Caveat: This is a student-project model and educational analysis, not betting or financial advice.*","coach_topics":["disclaimer","responsible_gambling","model_edge","variance","expected_value","kelly_criterion","cfb_specifics"]}
```


## 7. Application mock-up and skeleton

- Working skeleton: (`src/orchestrator/app/static/index.html`) served by the orchestrator.
  The page sends team names and a season to `POST /predict` and displays the predicted score, market
  comparison, Monte Carlo plot, narrative, and betting coach topics.
- UI screenshots with a finished prediction: `milestone2/logs/*.png`

![UI output1](./images/ui_output_snap1.png)
![UI output2](./images/ui_output_monte_carlo.png)
![UI output3](./images/ui_output_snap2.png)
![UI output4](./images/ui_output_snap3.png)


## 8. Notes & Limitations

- Opportunities exist to improve predictive performance of the regression model.  Given the project time constraints, these have not been prioritized.  As a result, the model has not been shown to beat sportsbook lines and should be considered  educational.
- The first run on an empty database needs one request with `"refresh": true`.
- Per design, retrieval/scraping filters to one team and season (football team performance varies significantly from season to season).  As a result, only a small number of chunks compete for each query. A larger semantic search is over the betting-guidance documents.
- Older game chunks are not removed as the season advances, so a team can have chunks from
  different data versions.
