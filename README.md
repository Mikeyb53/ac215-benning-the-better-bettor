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
| **Train Set** | **2018 – 2023** (~4,500 Games) | Feature engineering, baseline model learning, Jev routing rules. | Spread/Moneyline regression weights, opponent-adjusted EPA baselines. |
| **Validation Set** | **2024 – 2025** (~1,600 Games) | Hyperparameter tuning, probability calibration, prompt optimization. | Brier Score calibration, fractional Kelly multiplier tuning ($f^* = 0.25$). |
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
* Automated batch scrapers for `collegefootballdata.com` historical game logs (2018–2025).
* Feature pipeline calculating opponent-adjusted EPA/play and Success Rates while pruning garbage time.
* Baseline XGBoost regression model predicting game outcomes and point differentials.
* Time-series split infrastructure (Train: 2018–2023, Validation: 2024–2025).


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