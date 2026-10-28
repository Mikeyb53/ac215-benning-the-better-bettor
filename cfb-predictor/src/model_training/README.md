# model_training

Trains the points-scored model that `src/regression_service` serves, with every run tracked in
Weights & Biases (W&B). The same container runs on a laptop or as a Vertex AI custom job.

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
service account, the W&B key in Secret Manager, and the data upload). Run as yourself, for
example on the VM after `gcloud auth login`, or in Cloud Shell:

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
