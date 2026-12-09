# model_training

Trains the points-scored model that `src/regression_service` serves, with every run tracked in
Weights & Biases (W&B), and backtests it against a season of real betting lines. The same
container runs on a laptop, as a Vertex AI custom job (training alone), or as the four steps
of a Vertex AI Pipeline.

| Script | Pipeline step | What it does |
|---|---|---|
| `prepare.py` | 1 | Validates the training data; fetches the backtest season's games, scores and lines from CFBD |
| `train.py` | 2 | Trains the model on the seasons before the backtest season |
| `backtest.py` | 3 | Replays that season week by week as the app would have; calibrates the betting settings |
| `evaluate.py` | 4 | Promotes the model and calibration to `production/` if they pass the checks |
| `pipeline.py` | — | Defines the pipeline (Kubeflow Pipelines SDK) and submits it to Vertex AI |

**What the model learns.** Each training row is one team in one game (12,257 rows, 2018–2025).
The model predicts that team's points from how it played: success rate, explosiveness, PPA and
63 other stats (68 features). At prediction time the regression service feeds it Monte Carlo
samples of a team's recent games and its opponent's, so fresh stats reach predictions through
the weekly ETL refresh, not through retraining.

## What a run records

| Where | What |
|---|---|
| W&B run config | every `train.py` argument, data sha256, row counts, seasons, git commit, scikit-learn version |
| W&B metrics | train and test MAE, RMSE, R², residual standard deviation |
| W&B charts | top 20 feature importances |
| W&B artifacts | the dataset it read (`cfb-team-games`) and the model it produced (`points-model-gb` / `-rf`) |
| `--output-dir` | `model.joblib`, `feature_columns.json` (input order the model expects), `metrics.json` |

## Run locally

From this folder (on Windows add `--python 3.12`, since scikit-learn 1.6.1 has no wheels for newer Pythons):

```bash
uv run --frozen python train.py --data-uri ../../training/complete_df.csv --output-dir outputs --wandb-mode disabled
```

Use `--wandb-mode online` (after `wandb login`) to log the run to W&B. Useful options:
`--model rf`, `--n-estimators`, `--learning-rate`, `--max-depth`, `--split random` (the notebook's
80/20 split, for comparison), `--test-season`, `--seed`. Run `python train.py --help` for all of them.

Tests: `uv run --frozen python -m unittest discover -s tests`

## Run on Vertex AI

One-time setup (APIs, the `bettor-project-ml` bucket, Artifact Registry, the `bettor-trainer`
service account and its roles, the W&B and CFBD keys in Secret Manager, and the data upload).
Run as yourself, for example on the VM after `gcloud auth login`, or in Cloud Shell. It is
safe to rerun: steps that are already done are skipped.

```bash
bash scripts/setup_gcp.sh
```

Then each training run builds the image, pushes it and submits the job:

```bash
bash scripts/train_vertex.sh                                  # gradient boosting, 2025 holdout
bash scripts/train_vertex.sh --model rf --n-estimators 200    # another experiment
```

The job runs as `bettor-trainer`, which can only use the `bettor-project-ml` bucket and read the
`wandb-api-key` secret. It reads the W&B key from Secret Manager at startup, so the key never
appears in the job's settings. Results:

- W&B: project `better-bettor` (runs, metrics, charts, artifacts)
- GCS: `gs://bettor-project-ml/models/<run id>/`
- Console: Vertex AI > Training > Custom jobs (job logs are in Cloud Logging)

## The pipeline (Vertex AI Pipelines)

```
prepare ──► train ──► backtest ──► evaluate
```

```bash
bash scripts/run_pipeline.sh                    # build the image, then compile and submit the pipeline
bash scripts/run_pipeline.sh --no-promote       # a dry run: evaluate, but leave production alone
bash scripts/run_pipeline.sh --model rf --n-estimators 200
```

The submit step is Python, which signs in with Application Default Credentials, not your
`gcloud` login. On a VM those default to the VM's own service account, which can't create
pipeline jobs, so once per machine first run (and tick every box on Google's consent page):

```bash
gcloud auth application-default login --no-launch-browser
gcloud auth application-default set-quota-project bettor-project
```

The script builds and pushes the trainer image (tagged with the git commit), compiles
`pipeline.py` to `pipeline.yaml`, and submits it to run as `bettor-trainer`. It needs `uv` on
the machine you run it from (the Kubeflow and Vertex AI SDKs are in the `pipeline` dependency
group, not in the image). Each step passes its output folder to the next through the pipeline
root, `gs://bettor-project-ml/pipeline-root/`. Follow a run under Vertex AI > Pipelines; each
step's logs are in Cloud Logging, and train, backtest and evaluate each log a run to W&B.

**What each step writes**

| Step | Files |
|---|---|
| prepare | `team_games.csv` (validated; with the app's newest team-games added when given), `games.csv` (the season's FBS games, scores, one line each), `data_report.json` |
| train | `model.joblib`, `feature_columns.json`, `metrics.json` |
| backtest | `calibration.json`, `backtest_report.json`, `backtest_games.csv` (every prediction and bet) |
| evaluate | `decision.json` (also copied to `gs://bettor-project-ml/runs/<run id>/`); on promotion, the model and backtest files plus `promotion.json` in `gs://bettor-project-ml/production/` |

**The backtest.** For each game of the held-out season, from week 4 on (teams need three
earlier games), it predicts both scores the way the regression service does: Monte Carlo
samples of each team's earlier games that season, so nothing from the future leaks in. It
refuses a model that trained on that season. It then estimates:

| Setting | How |
|---|---|
| `home_field_pts` | the average gap between the actual and predicted margin at non-neutral sites |
| `margin_sd` | the standard deviation of the actual margin around the prediction |
| `model_weight` | the model/market blend with the lowest log loss on who won |

and replays the app's betting rules (one best bet per game, `MIN_EV`, the ±250 moneyline limit)
under the app's current settings and the calibrated ones, grading each bet at $1. `MIN_EV` and
the price limit are reported on, not tuned: one season is too little data to tune them honestly.

**The promotion checks (champion vs challenger).** The calibration must be in a plausible range
(catching a broken run), and the new model's test MAE and backtest margin MAE may be no more
than 0.05 points worse than production's. The evaluate step measures both head to head: it
scores the production model on the same held-out team-games, and replays the same held-out
games with it using the same random samples, so the two models are compared on identical data
even when production was tested on an earlier season. The first run is promoted on the range
check alone. Before replacing production, the old files are copied to
`gs://bettor-project-ml/production-archive/<time>/`, so a promotion can be rolled back.

**Automated retraining.** `.github/workflows/cfb-predictor-retrain.yml` runs the pipeline every
Tuesday from September to January, and on demand, with the app's current-season team-games
added (`--recent-team-games-uri`) and the current season held out, then rolls out the regression
service and orchestrator when a model is promoted. See
[docs/retraining.md](../../docs/retraining.md).

**2025 backtest results** (gradient boosting trained on 2018–2024; 601 games, weeks 4–16):

| | Model | Market (closing line) |
|---|---|---|
| Mean absolute error of the final margin | 13.5 points | 11.8 points |
| Against the spread, picking every game | 49.6% | — |

With the app's settings it would have made 461 bets, going 214–244–3 for +0.6% ROI against an
expected +15.4%: break-even, and far less than the model's edges suggested. Calibration gave
home field 3.65 points (the app uses 3.0), margin SD 17.05 (the app uses 15) and a model
weight of 0: blending in any of the model's win probability predicted winners worse than the
market alone, so the calibrated app places no bets. The model, not the strategy settings, is
what needs to improve; the backtest is the yardstick for trying.

## Reproducing a run

A run is defined by its image tag (the git commit), its arguments and its data (the sha256 in the
run config). Re-submitting `scripts/train_vertex.sh` with the same commit, `TAG` and arguments
against the same data gives the same model: gradient boosting is fully deterministic with a fixed
`--seed`, and a random forest matches to within floating-point rounding.

Reference results on `complete_df_2018_2025.csv` (gradient boosting, 100 trees, depth 3, seed 42):

| Split | Test MAE | Test RMSE | Test R² |
|---|---|---|---|
| `--split random` (reproduces the original notebook) | 4.91 | 6.22 | 0.815 |
| `--split season --test-season 2025` (default) | 4.84 | 6.20 | 0.811 |

## Multi-GPU / distributed training

Not applicable: these are scikit-learn tree models on about 12,000 rows, which train in seconds on
one CPU machine and can't use a GPU. The job uses a single `n1-standard-4` worker.
