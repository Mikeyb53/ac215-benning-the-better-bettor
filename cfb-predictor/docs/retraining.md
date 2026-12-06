# Automated retraining

The points model and the betting calibration are retrained once a week during the season, on
the newest games, and a new model only reaches the app if it does at least as well as the one
already serving. The workflow is
[`.github/workflows/cfb-predictor-retrain.yml`](../../.github/workflows/cfb-predictor-retrain.yml);
the training steps are the Milestone 3 Vertex AI Pipeline in
[`src/model_training`](../src/model_training/README.md).

```
 GitHub Actions (Tuesdays, Sep–Jan, or "Run workflow")
   │
   ├─ 1. refresh   POST bettor-etl /refresh ── CFBD ──► gs://bettor-project-app-data/complete_df.csv
   ├─ 2. build     trainer image, tagged with the commit ──► Artifact Registry
   ├─ 3. pipeline  Vertex AI Pipeline, runs as bettor-trainer, waited on
   │                 prepare   2018–2025 training data + the season's team-games from step 1
   │                 train     on the seasons before the current one
   │                 backtest  replays the current season, calibrates home field, margin SD, weight
   │                 evaluate  champion vs challenger on the same held-out data ──► promote or not
   └─ 4. roll out  (only on a promotion) new revisions of bettor-regression and bettor-orchestrator
```

## When it runs

- **On a schedule:** every Tuesday at 11:00 UTC from September through January, after the
  weekend's games and CFBD's Monday stat updates. There's nothing to train on in the off-season,
  so it doesn't run then.
- **By hand:** Actions → *cfb-predictor retrain* → *Run workflow*. Options: the season to hold out
  (empty = the current one; January counts as the previous year's season), whether to promote, and
  whether to rescrape the stats first. *Promote: no* is a dry run that reports the decision and
  changes nothing.

## How a new model is judged

The current season is held out: the challenger trains on every earlier season and is tested on
this season's games so far. The evaluate step then measures the production model (the champion)
on exactly the same data:

| Check | Champion vs challenger |
|---|---|
| Test MAE | points scored per team-game, on the same held-out team-games |
| Backtest margin MAE | the final margin, replaying the same games with the same random samples |
| Sane calibration | home field 0–6 points, margin SD 8–25, model weight 0–1 (catches a broken run) |

The challenger is promoted only if it passes all three, with a tolerance of 0.05 points on each
MAE. A tie passes, so a week with no better model still updates the calibration from the latest
games. If the champion was trained on the held-out season (possible only when an older season is
backtested by hand), it isn't compared head to head, because its numbers would look better than
they are.

Promoting copies the model, its metadata, the calibration and the backtest report to
`gs://bettor-project-ml/production/`, after archiving the previous files under
`production-archive/<time>/`. The decision, with every check's numbers, is in
`gs://bettor-project-ml/runs/<run id>/decision.json`, on the workflow run's summary page, and in
W&B (project `better-bettor`, job type `evaluate`).

## Getting the new model into the app

The regression service loads the model once, and the orchestrator reads the calibration once, at
start-up (both from the production folder, mounted read-only). After a promotion the workflow
starts a new revision of each by setting `MODEL_RELEASE` to the decision's timestamp, which keeps
the rest of each service's settings. Within a season the model itself usually stays the same,
because the training seasons haven't changed; what changes each week is the calibration, fitted
to more of the current season's games. The model gains a season each year.

## Rolling back

Copy the files from the archive folder back to `production/`, then start new revisions:

```bash
gcloud storage cp "gs://bettor-project-ml/production-archive/<time>/*" gs://bettor-project-ml/production/
for s in bettor-regression bettor-orchestrator; do
  gcloud run services update "$s" --region=us-central1 --update-env-vars=MODEL_RELEASE="rollback-$(date +%s)"
done
```

## Setup

The workflow signs in as the deployer account through Workload Identity Federation, as the deploy
workflow does. Rerun both setup scripts once (as a project owner) to add what retraining needs:

```bash
bash scripts/setup_github_deploy.sh                       # from cfb-predictor/
bash src/model_training/scripts/setup_gcp.sh              # from cfb-predictor/
```

`setup_github_deploy.sh` trusts the fork and the team repository by default; if you set
`GITHUB_REPOS`, include both, or the one left out can no longer deploy or retrain.

| Account | New permission | Why |
|---|---|---|
| bettor-deployer | Vertex AI User (project) | submit the pipeline, to run as bettor-trainer |
| bettor-deployer | Storage Object Viewer + Legacy Bucket Reader on `bettor-project-ml` | read the decision; the SDK checks the pipeline bucket's owner |
| bettor-trainer | Storage Object Viewer on `bettor-project-app-data` | read the season's team-games |

The deployer can already call the private ETL service (Cloud Run Admin) and push images.

## Cost

A run takes about 20 minutes: a few for the scrape and the image, and the pipeline's four steps on
Vertex AI's default machines (the backtest and evaluate steps ask for 4 CPUs and 8 GB). That is a
few dollars a month during the season.
