# The Better Bettor

**A college football prediction app with an AI "betting coach," built end to end and deployed on Google Cloud.**

The Better Bettor predicts the score of every college football game each week, compares the predictions with sportsbook lines, and ranks the games by expected value. An LLM-driven coach explains what the numbers mean and answers follow-up questions drawing on a corpus of betting explanatory and best practices documents. Users build a weekly plan, lock it before kickoff, and grade it against real results.

It was built as a three-person team project for Harvard's AC215 (MLOps and Production AI), Fall 2026. It is educational analysis, not betting advice: the model's rigorous backtest shows it does not reliably beat the market, and the app says so.

![This Week screen](cfb-predictor/docs/milestone4/images/app_this_week.png)

**Live app:** [bettor-web-541963950064.us-central1.run.app](https://bettor-web-541963950064.us-central1.run.app). The app asks for an access code before it runs the model or the LLM, because each run spins up a Cloud Run service. Contact me for the code (mib3657@g.harvard.edu). The screenshots and the short clip below show what it does.

![The betting coach streaming its analysis](cfb-predictor/docs/milestone4/images/LLM_working_1.gif)

## My role

I was the lead developer and built most of the application:

- **Data pipeline.** Scrapes and cleans team statistics from the College Football Data API (12,257 team-game rows, 2018 to 2025, 68 features) and refreshes them each week.
- **Prediction model.** A gradient boosting model of points scored, served by its own service with Monte Carlo simulation of each matchup. On the held-out 2025 season its error is 4.8 points (MAE, R² 0.81).
- **Automated training.** A four-step Vertex AI pipeline (prepare, train, backtest, evaluate) that promotes a new model to production only if it passes its checks. Every run is tracked in Weights & Biases.
- **Orchestrator API.** The one public API. It runs the betting math (expected value, fractional Kelly stake sizing), retrieves supporting stats from a Qdrant vector store (RAG), and streams the coach's analysis.
- **LLM coach.** The prompts and retrieval that let an LLM explain deterministic betting math without inventing numbers, and answer follow-up questions.
- **Frontend.** A React and TypeScript app with four screens: This Week, Matchup, Bet slip and Track record.
- **Testing and CI/CD.** 174 automated tests (unit, integration, contract and a Playwright browser test), seven parallel CI jobs with a 70% coverage floor, and automatic deployment on every merge to `main`.
- **Cloud deployment.** Cloud Run, and Kubernetes (GKE Autopilot) deployed with Pulumi, using Workload Identity and Secret Manager so no keys are stored in the code.

My teammates built the parts I did not: **Liwei Li** built the market-intelligence service (injury news extracted with Gemini on Vertex AI) and the odds ingestion pipeline into Cloud SQL, and **Dilzafer Singh** contributed reliability fixes across the services and the Vercel hosting option.

## What the backtest showed

The training pipeline replays a full held-out season (2025, 601 games) week by week, as the app would have seen it, with no future data leaking in. The model predicted final margins with an error of 13.5 points, against 11.8 points for the sportsbooks' closing lines. With the app's default rules it would have made 461 bets for a +0.6% return.

The lesson: the sportsbook lines are hard to beat, and the honest way to show that is to measure it. The app labels its picks as paper picks, shows the calibration on screen, and uses the backtest as the yardstick for any model change.

## How it works

```mermaid
flowchart LR
    U(("Browser")) --> FE["Frontend<br/>React on nginx"]
    FE -->|"/api/*"| OR["Orchestrator<br/>public API"]
    OR --> ETL["ETL worker"] --> CFBD["College Football Data"]
    OR --> REG["Regression service"]
    OR <--> VDB[("Qdrant<br/>vector store")]
    OR <--> PL[("Plans store")]
    OR --> LLM["LLM API"]
    PIPE["Vertex AI Pipeline"] --> MLB[("Model bucket<br/>production model")] --> REG
```

One design rule runs through the app: **the math is deterministic, and the LLM only explains it.** Win probabilities, expected value and stake sizes are computed in code and tested. The coach receives those numbers plus retrieved stats, and explains them in plain language.

| Layer | Technologies |
|---|---|
| Data and model | Python, pandas, scikit-learn (gradient boosting), Monte Carlo simulation |
| ML operations | Vertex AI Pipelines (Kubeflow), Weights & Biases, Cloud Storage |
| Retrieval and LLM | Qdrant, fastembed (bge-small), streamed LLM responses (server-sent events) |
| Services | FastAPI, Docker Compose |
| Frontend | React 19, TypeScript, Tailwind CSS, Vite |
| Testing and CI/CD | unittest and coverage, Vitest, Playwright, ruff, GitHub Actions |
| Cloud | Google Cloud Run, GKE Autopilot, Pulumi, Secret Manager, Workload Identity Federation |

## The four screens

| Screen | What it does |
|---|---|
| **This Week** | Every game as a card: the predicted score, the line, the model's and the market's win chance, and the best bet with its expected value |
| **Matchup** | Score distributions, recent news, and the betting coach, which streams its analysis and takes follow-up questions |
| **Bet slip** | Suggested stakes (fractional Kelly with caps), a simulated range of outcomes for the week, and Lock plan |
| **Track record** | Return, record, beat-the-close rate, a season profit chart, and grading of locked weeks |

| Matchup with the coach | Bet slip |
|---|---|
| ![Matchup](cfb-predictor/docs/milestone4/images/app_matchup.png) | ![Bet slip](cfb-predictor/docs/milestone4/images/app_bet_slip.png) |

## Repository map

| Folder | What is in it |
|---|---|
| [`cfb-predictor/`](cfb-predictor/) | The main app: frontend, orchestrator, ETL worker, regression service, model training, deployment |
| [`market-intelligence/`](market-intelligence/) | The injury-news service (Liwei Li) |
| [`odds-pipeline/`](odds-pipeline/), [`Sql/`](Sql/) | Scheduled odds and scores ingestion into Postgres (Liwei Li) |
| [`.github/workflows/`](.github/workflows/) | CI and continuous deployment |

## Run it locally

You need Docker with Compose, a free [collegefootballdata.com](https://collegefootballdata.com) API key and an Anthropic API key.

```bash
git clone https://github.com/Mikeyb53/ac215-benning-the-better-bettor.git
cd ac215-benning-the-better-bettor/cfb-predictor
cp .env.example .env            # add ANTHROPIC_API_KEY and CFBD_API_KEY
docker compose up --build -d
```

Open http://localhost:3000 and click **Refresh data** once to load the season's stats.

## Course write-ups

The detailed milestone documents, with design, testing and deployment evidence:

- [Milestone 4: app design, frontend, CI and testing](cfb-predictor/docs/milestone4/README.md) and the [design document](cfb-predictor/docs/milestone4/design.md)
- [Milestone 3: training pipeline, backtest, Cloud Run, monitoring](cfb-predictor/docs/milestone3/README.md)
- [Milestone 2: services and data](cfb-predictor/docs/milestone2/README.md)
- [Kubernetes deployment](cfb-predictor/docs/gke_deployment.md) and [continuous deployment](cfb-predictor/docs/continuous_deployment.md)

---

Team: Michael Benning, Liwei Li, Dilzafer Singh. AC215/E115, Harvard Extension School, Fall 2026.
