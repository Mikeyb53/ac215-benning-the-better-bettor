# A Better Bettor: Sharp Sports Analytics & Multi-Agent Intelligence System

## System Overview & Architecture

**A Better Bettor** is an end-to-end multi-agent framework designed to transform recreational sports bettors ("squares") into analytical, data-driven decision-makers ("sharps"). Moving beyond simple static pre-game odds calculations, the system operates across the full match lifecycle—**Before, During, and After the Game**.

The architecture uses a hybrid model design: **Jev (TypeSafe's System 1 probabilistic model)** acts as a zero-latency, deterministic decision and routing engine, while **System 2 Large Language Models (LLMs)** handle context synthesis, reasoning, and interactive mentorship.

```
                                +---------------------------+
                                |  User Interaction Layer   |
                                +-------------+-------------+
                                              |
                                              v
                                +---------------------------+
                                |  Jev System 1 Dispatcher  |
                                |  & Safety Guardrail       |
                                +-------------+-------------+
                                              |
     +----------------------------------------+----------------------------------------+
     |                                        |                                        |
     v                                        v                                        v
+--------------------------+    +--------------------------+    +--------------------------+
| BEFORE-GAME PHASE        |    | DURING-GAME PHASE        |    | AFTER-GAME PHASE         |
| (Pre-Match Intelligence) |    | (Real-Time Game Casting) |    | (Post-Mortem & Coaching) |
+------------+-------------+    +------------+-------------+    +------------+-------------+
             |                               |                               |
  +----------+----------+         +----------+----------+         +----------+----------+
  | Data & Feature      |         | Live Telemetry &    |         | Result Settlement & |
  | Ingestion Agent     |         | Stream Agent        |         | PnL Tracking Agent  |
  +----------+----------+         +----------+----------+         +----------+----------+
             |                               |                               |
  +----------+----------+         +----------+----------+         +----------+----------+
  | Predictive Model    |         | Real-Time Live Odds |         | Bet Performance     |
  | Agent (Regression)  |         | & In-Play Analytics |         | & CLV Analyzer      |
  +----------+----------+         +----------+----------+         +----------+----------+
             |                               |                               |
  +----------+----------+         +----------+----------+         +----------+----------+
  | Market Intelligence |         | Dynamic Play-by-Play|         | Post-Game Sharp     |
  | Agent (The-Odds-API)|         | Commentary Agent    |         | Debrief & Coach     |
  +----------+----------+         +----------+----------+         +----------+----------+
             |                               |                               |
             +-------------------------------+-------------------------------+
                                             |
                                             v
                                +---------------------------+
                                |  Educational Mentorship   |
                                |  & Sharp Coaching Agent   |
                                +---------------------------+

```

---

## Agent Roles Across Match Lifecycle

### Phase A: BEFORE-GAME (Pre-Match Intelligence)

* **Data & Feature Ingestion Agent:** Scrapes game logs and metrics from collegefootballdata.com, filtering out garbage-time plays and computing opponent-adjusted Success Rates and Expected Points Added (EPA).
* **Predictive Model Agent:** Executes custom regression architectures (XGBoost / Random Forest) to produce raw win/loss probabilities, point spreads, and expected totals.
* **Market Intelligence Agent:** Fetches real-time odds via [the-odds-api.com](http://www.the-odds-api.com), strips sportsbook vigorish (de-vigs market lines), and isolates positive Expected Value ($EV > 0$) opportunities.
* **Pre-Game Sharp Strategist:** Recommends optimal wager sizing using fractional Kelly Criterion ($f^*$) and flags high-risk parlay traps.

### Phase B: DURING-GAME (Real-Time Game Casting & In-Play Analytics)

* **Live Telemetry & Stream Agent:** Ingests live play-by-play telemetry via WebSocket / Server-Sent Event (SSE) streams.
* **Real-Time Live Odds & In-Play Analytics Agent:** Dynamically updates game win probabilities after every down and flags live mispriced lines across sportsbooks.
* **Dynamic Play-by-Play Commentary Agent:** Generates real-time analysis explaining game state shifts (e.g., *"Harvard QB injured; expected drive efficiency drops 22%. Live line shifted from -3.5 to +1.5"*).

### Phase C: AFTER-GAME (Post-Mortem & Square-to-Sharp Coaching)

* **Result Settlement & PnL Tracking Agent:** Automatically logs outcomes, settles virtual wagers, and updates historical bankroll records.
* **Bet Performance & CLV Analyzer:** Measures **Closing Line Value (CLV)**—evaluating whether wagers were placed at better odds than the final market closing line.
* **Post-Game Sharp Debrief & Coach:** Conducts post-mortem evaluations focused on decision quality over outcome luck, mitigating cognitive biases such as bad-beat frustration or recency bias.

---

## Model Training, Validation, & Evaluation Plan

To prevent temporal data leakage, all historical game data is split chronologically (out-of-time split).

```
                               +-------------------------------------+
                               | Historical Game & Odds Ingestion    |
                               +------------------+------------------+
                                                  |
                 +--------------------------------+--------------------------------+
                 |                                |                                |
                 v                                v                                v
+--------------------------------+ +--------------------------------+ +--------------------------------+
|    Predictive Analytics Agent   | |    Market Intelligence Agent   | |    Risk & Bankroll Agent       |
| Metric: MAE, Log Loss, Brier   | | Metric: De-Vigged CLV Gap      | | Metric: Simulated ROI & Drawdown|
+--------------------------------+ +--------------------------------+ +--------------------------------+

```

### Chronological Data Splits

| Dataset Split | Temporal Range | Primary Objective | Key Outputs |
| --- | --- | --- | --- |
| **Train Set** | **June 6, 2020 – 2023** | Feature engineering, baseline model learning, Jev routing rules. | Spread/Moneyline regression weights, opponent-adjusted EPA baselines. |
| **Validation Set** | **2024 – 2025** | Hyperparameter tuning, probability calibration, prompt optimization. | Brier Score calibration, fractional Kelly multiplier tuning ($f^* = 0.25$). |
| **Test Set** | **2026 Season** (Weeks 1–5) | Out-of-sample backtesting, simulated wagering against closing lines. | Closing Line Value (CLV) yield, simulated bankroll $ROI$, Sharpe Ratio. |

### Evaluation Metrics

1. **Predictive Analytics Agent:** Brier Score ($\frac{1}{N}\sum (p_t - y_t)^2$) for probability calibration and MAE for point differential.
2. **Market Intelligence Agent:** CLV Yield (% of bets beating the market closing line).
3. **Risk & Bankroll Agent:** Expected Value ($EV$) return yield and Maximum Drawdown.

---

## Continuous Recalibration & Deployment Pipeline

The production framework uses a Continuous Training / Continuous Deployment (CT/CD) loop to adapt to roster turnover, injuries, and meta-shifts.

```
                 +-----------------------------------+
                 |    Production Inference & Logs    |
                 +-----------------+-----------------+
                                   |
                                   v
                 +-----------------------------------+
                 |      Continuous Monitoring        |
                 | (Population Stability Index / PSI)|
                 +-----------------+-----------------+
                                   |
                +------------------+------------------+
                |                                     |
             (Shift Detected?)                      (Stable)
                |                                     |
                v                                     v
+-------------------------------+   +-----------------------------------+
| Automated Ingestion &         |   | Maintain Current Champion Model   |
| Continuous Training Pipeline  |   +-----------------------------------+
+---------------+---------------+
                |
                v
+-------------------------------+
|  Champion-Challenger Gate     |
| (Validation & Brier Check)    |
+---------------+---------------+
                |
                v
+-------------------------------+
|   Zero-Downtime Rollout       |
| (Blue-Green / Shadow Deploy)  |
+-------------------------------+

```

### Drift Detection & Automated Retraining

* **Population Stability Index (PSI):** Automatically monitors feature distribution shifts week-over-week.
* $PSI < 0.10$: Baseline stable.
* $0.10 \le PSI < 0.25$: Marginal shift; flags feature for observation.
* $PSI \ge 0.25$: High drift; triggers automated retraining pipeline.


* **Weekly Retraining Schedule:** Automated retraining executes every Monday at 02:00 UTC using recent game logs and recency-weighted decay.

### Champion-Challenger Deployment Gating

Before promotion, new models run in shadow mode alongside production:

1. **Gate 1 (Probability Calibration):** Candidate Brier score must equal or exceed current production model.
2. **Gate 2 (Market Performance):** Simulated CLV yield must remain positive ($EV > 0$).
3. **Gate 3 (Latency Guardrail):** System 1 (Jev) routing latency must remain below $20\text{ ms}$.

### Zero-Downtime Cutover

Production deployments utilize containerized microservices managed via **Blue-Green Deployment**. Traffic is atomically cut over from Blue to Green once health checks pass, with automated circuit breakers triggering instant rollbacks if latency exceeds $500\text{ ms}$ or error rates spike $>1\%$.

The project plan and execution roadmap detailing the **MVP+ delivery** and **simulated MVP++ game casting** have been generated below in Markdown format:


# Better Bettor: Project Plan & Execution Roadmap

## 1. Project Overview & Scope Alignment

The **Better Bettor** project aims to transform recreational sports bettors ("squares") into data-driven decision-makers ("sharps") through a multi-agent AI system covering the pre-game, in-game, and post-game lifecycles.

### Feature Deliverable Matrix

| Lifecycle Phase | Component / Capability | Implementation Target | Complexity & Delivery Level |
| --- | --- | --- | --- |
| **Pre-Game** | Historical Game & Odds Scraping | `collegefootballdata.com` & `the-odds-api.com` batch pipeline | **MVP+ (Full Delivery)** |
| **Pre-Game** | Win/Loss & Score Prediction | Custom XGBoost Regression Engine | **MVP+ (Full Delivery)** |
| **Pre-Game** | Market Line Analysis & De-vigging | Expected Value ($EV > 0$) & Fractional Kelly Sizing | **MVP+ (Full Delivery)** |
| **System Routing** | Low-Latency Intent Dispatcher | Jev System 1 Deterministic Router | **MVP+ (Full Delivery)** |
| **In-Game** | Real-Time Telemetry Streaming | Simulated Play-by-Play Event Replay Engine | **Simulated MVP++** |
| **In-Game** | In-Play Odds Adjustment & Casting | Dynamic Win-Probability Recalibration & Commentary | **Simulated MVP++** |
| **Post-Game** | Settlement & Performance Tracking | Closing Line Value (CLV) Yield & Bankroll PnL Ledger | **MVP+ (Full Delivery)** |
| **Post-Game** | Interactive Mentorship & Debrief | LLM-based "Square-to-Sharp" Coaching Agent | **MVP+ (Full Delivery)** |

---

## 2. Team Allocation & Resource Plan

* **Team Size:** 3 Data Engineers / Data Scientists
* **Project Duration:** 8 Weeks (2 Months)

```
+-----------------------------------------------------------------------------------+
|                                  3-PERSON TEAM                                    |
+--------------------------+--------------------------+-----------------------------+
|    Engineer 1 (DE/MLOps) |     Engineer 2 (ML/DS)   |    Engineer 3 (Backend/AI)  |
+--------------------------+--------------------------+-----------------------------+
| • Ingestion Pipelines    | • Feature Engineering    | • Jev System 1 Integration  |
| • PostgreSQL / Storage   | • XGBoost Model Training | • LLM Agent Harness         |
| • Docker & CI/CD Pipelines | • Brier Score Tuning     | • Play Replay Simulator     |
| • Drift Monitoring (PSI) | • Backtesting Engine     | • API Gateway & Frontend UI |
+--------------------------+--------------------------+-----------------------------+

```

---

## 3. Five-Milestone Delivery Roadmap

```
+-----------------------------------------------------------------------------------+
|                             8-WEEK ROADMAP TIMELINE                               |
+-----------------------------------------------------------------------------------+
|  Weeks 1-2  |  Milestone 1: Foundation, Data Engineering & Baseline Model        |
|  Weeks 3-4  |  Milestone 2: Jev Routing, EV Calculations & MVP Baseline           |
|  Weeks 5-6  |  Milestone 3: Post-Game CLV Debrief & Interactive Sharp Coach       |
|  Week 7     |  Milestone 4: Simulated MVP++ Live Casting & Event Replay           |
|  Week 8     |  Milestone 5: Continuous Training (CT/CD), Testing & Deployment     |
+-----------------------------------------------------------------------------------+

```

### Milestone 1: Data Infrastructure & Baseline Prediction Model

* **Timeline:** Weeks 1–2
* **Target Deliverables:**
* Automated batch scrapers for `collegefootballdata.com` historical game logs (2018–2025) and The Odds API historical odds (June 6, 2020–2025).
* Feature pipeline calculating opponent-adjusted EPA/play and Success Rates while pruning garbage time.
* Baseline XGBoost regression model predicting game outcomes and point differentials.
* Time-series split infrastructure (Train: June 6, 2020–2023, Validation: 2024–2025), aligned with The Odds API historical odds coverage.


* **Exit Gate:** Baseline model achieves MAE and Brier score outperforming raw betting odds baselines on the validation set.

### Milestone 2: Jev System 1 Routing & Pre-Game Market Analytics (MVP Launch)

* **Timeline:** Weeks 3–4
* **Target Deliverables:**
* Integration of **Jev System 1** model for sub-50ms intent classification and guardrails.
* Market Intelligence module consuming `the-odds-api.com` to calculate de-vigged implied probabilities.
* Fractional Kelly Criterion ($f^* = 0.25$) risk management agent.
* Direct JSON-to-LLM prompt pipeline for pre-game match summaries (skipping vector DB for numbers).


* **Exit Gate:** End-to-end pre-game pipeline generates predictions and positive $EV$ flags in under 2 seconds.

### Milestone 3: Post-Game CLV Analyzer & Sharp Coaching Agent (MVP+ Complete)

* **Timeline:** Weeks 5–6
* **Target Deliverables:**
* Post-game settlement engine matching game results with placed mock bets.
* **Closing Line Value (CLV)** yield calculator measuring beat-the-closing-line percentage.
* Interactive Sharp Coach LLM agent providing post-mortem analysis on decision quality vs. outcome luck.
* Containerization of all core microservices via Docker.


* **Exit Gate:** Complete MVP+ workflow functional across Pre-Game Analysis and Post-Game Debrief.

### Milestone 4: Simulated MVP++ Live Game Casting Engine

* **Timeline:** Week 7
* **Target Deliverables:**
* Play-by-play mock stream engine replaying historical game event logs via WebSockets.
* In-play probability update agent recalculating win metrics after simulated drives.
* Real-time game casting commentary generator producing live tactical updates.


* **Exit Gate:** Simulated live stream renders play-by-play commentary and dynamic win-probability graphs at 1-second interval ticks without memory leaks.

### Milestone 5: CT/CD Pipeline, Model Recalibration & Final Deployment

* **Timeline:** Week 8
* **Target Deliverables:**
* Automated Population Stability Index (PSI) drift monitoring pipeline.
* Automated Monday 02:00 UTC weekly retraining job trigger.
* Champion-Challenger validation gating (Brier Score & CLV checks).
* Blue-Green deployment scripts and system presentation materials.


* **Exit Gate:** Zero-downtime model promotion verified in staging; final project repository documentation finalized.

---

## 4. Continuous Recalibration & Operational Plan

```
                 +-----------------------------------+
                 |    Production Inference & Logs    |
                 +-----------------+-----------------+
                                   |
                                   v
                 +-----------------------------------+
                 |      Continuous Monitoring        |
                 | (Population Stability Index / PSI)|
                 +-----------------+-----------------+
                                   |
                +------------------+------------------+
                |                                     |
             (Shift Detected?)                      (Stable)
                |                                     |
                v                                     v
+-------------------------------+   +-----------------------------------+
| Automated Ingestion &         |   | Maintain Current Champion Model   |
| Continuous Training Pipeline  |   +-----------------------------------+
+---------------+---------------+
                |
                v
+-------------------------------+
|  Champion-Challenger Gate     |
| (Validation & Brier Check)    |
+---------------+---------------+
                |
                v
+-------------------------------+
|   Zero-Downtime Rollout       |
| (Blue-Green / Shadow Deploy)  |
+-------------------------------+

```

* **Monitoring Thresholds:** Feature drift ($PSI \ge 0.25$) or probability calibration degradation ($>15\%$ drop in Brier Score) automatically triggers model recalibration.
* **Deployment Safeguards:** Champion-Challenger gates enforce that candidate models must demonstrate superior Brier Scores and positive CLV yields before Blue-Green cutover.

## 5. Reference

* https://medium.com/@bentodd_46499/how-to-compare-point-spreads-and-moneylines-39de94538a7d
* https://medium.com/@bentodd_46499/finding-value-comparing-espn-fpi-to-betting-markets-for-cfp-championship-b08c5321dea9
* https://medium.com/@bentodd_46499/building-a-database-for-historical-sports-betting-spreads-with-the-odds-api-5575fb87d650

## 6. Development Setup

### Local historical odds ingestion

The odds pipeline connects to the `bettor_db` PostgreSQL database through the
Cloud SQL Auth Proxy. The proxy uses the Cloud SQL instance
`ac215-l3d-labs:us-east1:l3d-labs-database`; the application connects to the
proxy on `127.0.0.1:5433`.

1. Install `uv` and the Cloud SQL Auth Proxy. On macOS with Homebrew:

   ```sh
   brew install uv cloud-sql-proxy
   ```

2. In Cloud SQL Studio, connect to the `postgres` database and create
   `bettor_db` if it does not exist:

   ```sql
   CREATE DATABASE bettor_db;
   ```

   Then select `bettor_db` in Studio and run
   [`Sql/setup_bb_historical_odds.sql`](./Sql/setup_bb_historical_odds.sql)
   to create the `game_tracker` schema and tables. If the database or schema
   already exists, do not rerun the `CREATE DATABASE` statement; run the setup
   script only once for an empty database because its table creation statements
   are not idempotent.

   For an existing database, run
   [`Sql/update_game_split_category.sql`](./Sql/update_game_split_category.sql)
   to refresh the generated split flag on `game_tracker.games`. It classifies
   games from June 6, 2020 through 2023 as `TRAIN`, 2024–2025 as `VALIDATION`,
   and 2026 as `TEST`; earlier games and other years are `OTHER`.

3. From the repository root, start the proxy with the service-account key stored
   outside this repository at `../secrets/ac215-l3d-labs-better-bettor.json`.
   Keep the proxy running:

   ```sh
   cloud-sql-proxy \
     --credentials-file="../secrets/ac215-l3d-labs-better-bettor.json" \
     ac215-l3d-labs:us-east1:l3d-labs-database \
     --port 5433
   ```

4. In a second terminal, install the pipeline and configure credentials for
   that terminal session. Use `database.username`, `database.password`, and
   `the_odds_api_key` from the service-account JSON. For the local proxy, the
   database URL must point to `127.0.0.1:5433` and `bettor_db`; `sslmode=disable`
   is for the local application-to-proxy connection only. The proxy encrypts
   its Cloud SQL connection. Do not commit actual credentials:

   ```sh
   cd odds-pipeline
   uv sync
   export DATABASE_URL='postgresql://DB_USER:URL_ENCODED_PASSWORD@127.0.0.1:5433/bettor_db?sslmode=disable'
   export ODDS_API_KEY="$(jq -r '.the_odds_api_key' ../../secrets/ac215-l3d-labs-better-bettor.json)"
   ```

   Historical odds ingestion uses `ODDS_API_KEY` when set; otherwise it reads
   `the_odds_api_key` from that secrets JSON by default. If the key was updated
   in the JSON while this terminal still has an older `ODDS_API_KEY`, rerun the
   `export` command above before ingesting. Never print or commit the key.

5. Run ingestion with a timezone-aware ISO 8601 snapshot timestamp:

   ```sh
   uv run odds-pipeline '2025-11-01T12:00:00Z'
   ```

   For daily scheduled collection, use the date-driven entry point instead of
   a hard-coded season schedule:

   ```sh
   uv run python -m odds_pipeline.ingest_daily --dry-run
   uv run python -m odds_pipeline.ingest_daily
   uv run python -m odds_pipeline.ingest_daily --date 2026-10-13
   ```

   The default target is the latest elapsed **12:00 UTC**: today at or after
   noon UTC, yesterday before noon. `--date YYYY-MM-DD` selects a past snapshot
   for replay; a target whose noon UTC has not arrived fails explicitly.
   Schedule daily execution at **12:15 UTC** to allow a publication buffer.
   This still uses the paid historical endpoint, not the current-odds endpoint.

   Every returned game is stored, including games scheduled months ahead.
   There is no same-day game requirement or future-game cutoff. Availability
   depends on which games and bookmaker markets the provider offered at the
   requested snapshot time; this does not fetch future snapshots.

   Each real invocation makes one API request, even on days with no games or
   when rerunning the same date. Existing snapshot rows are deduplicated by
   the database, but retries can still consume credits. With the current two
   markets and one region, budget up to 20 credits per invocation.
   `--dry-run` requires neither credentials nor database access. Missed days
   must be replayed explicitly with `--date`; no automatic catch-up is implied.

   Preview and then ingest one historical odds snapshot per scheduled FBS
   game date. Historical season modules are available for 2020–2025; 2026 is
   the currently configured season schedule:

   ```sh
   uv run python -m odds_pipeline.ingest_2020 --dry-run
   uv run python -m odds_pipeline.ingest_2020
   uv run python -m odds_pipeline.ingest_2021 --dry-run
   uv run python -m odds_pipeline.ingest_2021
   uv run python -m odds_pipeline.ingest_2022 --dry-run
   uv run python -m odds_pipeline.ingest_2022
   uv run python -m odds_pipeline.ingest_2023 --dry-run
   uv run python -m odds_pipeline.ingest_2023
   uv run python -m odds_pipeline.ingest_2024 --dry-run
   uv run python -m odds_pipeline.ingest_2024
   uv run python -m odds_pipeline.ingest_2025 --dry-run
   uv run python -m odds_pipeline.ingest_2025
   uv run python -m odds_pipeline.ingest_2026 --dry-run
   uv run python -m odds_pipeline.ingest_2026
   ```

   Each request uses `12:00 UTC` on the listed game date; The Odds API returns
   the closest available snapshot at or before that timestamp. The configured
   schedules contain 77 dates for 2020, 81 for 2021, 80 for 2022, 82 for 2023,
   92 for 2024, 91 for 2025, and 26 currently listed dates for 2026. The 2021
   through 2025 schedules include postseason dates and championships. The
   configured 2026 list currently stops at October 11 and does not include
   later-season or postseason dates; update `ingest_2026.py` as needed. With
   the current two markets and one region, the maximum costs are 1,540, 1,620,
   1,600, 1,640, 1,840, 1,820, and 520 credits respectively if every request
   returns odds; empty responses are not charged.

   Snapshot timestamps later than the current UTC time are deferred, including
   when `--force` is used. This makes the 2026 runner safe to rerun as the
   season progresses; rerun it to pick up newly eligible dates. By default,
   dates with a same-day game snapshot already in the database are skipped.
   Use `--force` only when you intentionally want to request those dates again.
   `--dry-run` lists every configured timestamp and estimated maximum credits
   without querying the database or calling The Odds API.

   To ingest live and recently completed NCAAF scores (up to three days back):

   ```sh
   uv run score-ingestion --days-from 3
   ```

   The Scores endpoint costs 2 API credits when `daysFrom` is provided. It only
   returns recent/live/upcoming events, not arbitrary historical seasons.
   Re-run it regularly to capture final scores; scored games are inserted or
   updated in `game_tracker.scores`.

   To backfill scores for existing historical games, configure a
   CollegeFootballData API key in the same terminal session. Keep the key out
   of source control and do not put it in the service-account JSON:

   ```sh
   export CFBD_API_KEY='YOUR_COLLEGEFOOTBALLDATA_API_KEY'
   uv run score-ingestion --source cfbd
   ```

   This uses CollegeFootballData's historical games data and only inserts
   scores for matching games already present in `game_tracker.games`; it does
   not create games or overwrite existing score rows. Review the command
   output for unmatched games.

### Running the odds pipeline in Docker

For separate odds/score containers on a Compute Engine VM, use the
[Compose and systemd deployment guide](./odds-pipeline/deploy/README.md).
It includes protected environment templates, Cloud SQL proxy networking,
installation, daily odds and adaptive score timers, and operational checks.
The Market Intelligence **Pipelines** tab adds authenticated read-only run
history, freshness/coverage, quota, and observed host timer state. Apply the
[observability migration](./Sql/pipeline_ops/001_observability.sql) and follow
the deployment guide's observability rollout before upgrading the producers.
It does not enable schedules or execute paid ingestion from the browser.

Build the image from the repository root:

```sh
docker build -t odds-pipeline \
  -f odds-pipeline/Dockerfile odds-pipeline
```

The image defaults to a no-API `ingest_daily --dry-run` so starting a container
cannot unexpectedly spend credits. To run ingestion, create a
local environment file named `.env.docker` in `odds-pipeline` (it is excluded
from the Docker build context and must not be committed) with the runtime
configuration:

```dotenv
DATABASE_URL=postgresql://USER:PASSWORD@host.docker.internal:5433/bettor_db?sslmode=disable
ODDS_API_KEY=YOUR_ODDS_API_KEY
CFBD_API_KEY=YOUR_COLLEGEFOOTBALLDATA_API_KEY
```

`host.docker.internal` lets the container reach the Cloud SQL Auth Proxy running
on the host; `127.0.0.1` inside the container would point back to the container
itself. Then run a dry-run:

```sh
docker run --rm --env-file ./odds-pipeline/.env.docker odds-pipeline \
  python -m odds_pipeline.ingest_2024 --dry-run
```

To actually ingest, remove `--dry-run`. Each eligible, non-skipped date makes a
paid historical Odds API request; use `--force` only when intentionally
re-requesting dates that already have snapshots in a season runner.

For daily odds collection, explicitly override the dry-run default:

```sh
docker run --rm --env-file ./odds-pipeline/.env.docker odds-pipeline \
  python -m odds_pipeline.ingest_daily
```

For adaptive recent-score collection, trigger this one-shot command every
15 minutes at UTC minutes `00`, `15`, `30`, and `45`:

```sh
docker run --rm --env-file ./odds-pipeline/.env.docker odds-pipeline \
  python -m odds_pipeline.poll_scores
```

At minute `00`, it always calls the recent-score API (three-day lookback).
At minutes `15`, `30`, and `45`, it first checks the database and calls the API
only if an NCAAF game kicked off within the preceding six hours, inclusive,
and has no score marked completed. This includes games with missing or null
completion status. Future games, completed games, and unfinished games older
than six hours do not enable fast polling. This is a kickoff-based heuristic,
not an authoritative live-game status: delayed or postponed games may cause
extra polls, and unusually long games revert to hourly collection after six
hours. No API call is made for a skipped quarter-hour; the database check still
runs. Database/API errors fail the command rather than silently skipping work.

On a Compute Engine Linux VM, configure a host `systemd` timer with
`OnCalendar=*-*-* *:00/15:00 UTC` and `AccuracySec=1s`. Its `Type=oneshot`
service should run the command above with the VM's database networking and
runtime secrets configured. Do not enable randomized delay or off-quarter-hour
catch-up for this wall-clock gate; use the next scheduled tick after downtime.
The command rejects triggers outside quarter-hour minutes. Use one service
instance to prevent overlapping runs and alert on failures; it checks the
current database state anew each tick, with no local polling-state file.
New kickoffs in the database are detected on the next quarter-hour tick even
while the previous state was idle. API-only games absent from the database
are discovered by the hourly poll.

The polling command does not run a persistent loop. Keep `score-ingestion
--source odds-api --days-from 3` available for manual runs at any time.
No VM timer is installed by building or running this image.

These are one-shot jobs; schedule them on the host rather than running cron
inside the image. The `host.docker.internal` example above targets local Docker
Desktop development; a Compute Engine Linux VM needs its own explicitly
configured container-to-proxy network.

A CFBD score backfill can be
run with:

```sh
docker run --rm --env-file ./odds-pipeline/.env.docker odds-pipeline \
  score-ingestion --source cfbd
```

The database user must have permission to insert and update rows in the
`game_tracker` tables. The pipeline writes fully-qualified table names, and
creates the `sports` and `bookmakers` reference rows before games and odds
snapshots. API and database errors are reported to the terminal; credentials
are not included in API error messages.

The service account used by the proxy needs the Cloud SQL Client IAM role
(`roles/cloudsql.client`) on the project or instance. PostgreSQL authentication
is separate and uses the database username and password configured in the
service-account JSON.

If the instance is configured for Cloud SQL IAM database authentication
instead of PostgreSQL passwords, the proxy and `DATABASE_URL` must be configured
for IAM database authentication; the service-account key by itself does not
enable it.
