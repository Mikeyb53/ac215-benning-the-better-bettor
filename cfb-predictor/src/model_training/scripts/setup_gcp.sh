#!/usr/bin/env bash
# One-time Google Cloud setup for Vertex AI training and the pipeline. Run it as yourself (not
# the VM's service account), e.g. on the VM after `gcloud auth login`, or in Cloud Shell.
# Safe to rerun: each step skips what already exists, so a rerun only adds what's missing.
# Usage: bash scripts/setup_gcp.sh            (override the defaults below with env vars)
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
ML_BUCKET="${ML_BUCKET:-bettor-project-ml}"
APP_DATA_BUCKET="${APP_DATA_BUCKET:-bettor-project-app-data}"   # the ETL's complete_df.csv (retraining reads it)
AR_REPO="${AR_REPO:-better-bettor}"
TRAINER_SA="bettor-trainer@${PROJECT_ID}.iam.gserviceaccount.com"
DATA_FILE="$(dirname "$0")/../../../training/complete_df.csv"

# Retry a command a few times: a new service account takes up to a minute to be usable in IAM
retry() {
  for attempt in 1 2 3 4 5 6; do
    if "$@" > /dev/null; then return 0; fi
    echo "  not ready yet, retrying in 15s ($attempt/6)..."
    sleep 15
  done
  "$@" > /dev/null
}

# Create a secret from a hidden prompt, unless it already exists
add_secret() {
  local name="$1" prompt="$2" value
  if gcloud secrets describe "$name" --project="$PROJECT_ID" > /dev/null 2>&1; then
    echo "  secret $name already exists (add a new version with: gcloud secrets versions add $name --data-file=-)"
  else
    read -rsp "$prompt (input is hidden): " value && echo
    gcloud secrets create "$name" --project="$PROJECT_ID" --replication-policy=automatic
    printf '%s' "$value" | gcloud secrets versions add "$name" --project="$PROJECT_ID" --data-file=-
  fi
  retry gcloud secrets add-iam-policy-binding "$name" --project="$PROJECT_ID" \
    --member="serviceAccount:${TRAINER_SA}" --role=roles/secretmanager.secretAccessor
}

echo "Enabling APIs..."
gcloud services enable aiplatform.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com --project="$PROJECT_ID"

echo "Bucket gs://${ML_BUCKET} for training data, models and pipeline runs..."
gcloud storage buckets describe "gs://${ML_BUCKET}" > /dev/null 2>&1 \
  || gcloud storage buckets create "gs://${ML_BUCKET}" --project="$PROJECT_ID" --location="$REGION" \
       --uniform-bucket-level-access --public-access-prevention

echo "Artifact Registry repository ${AR_REPO} for the trainer image..."
gcloud artifacts repositories describe "$AR_REPO" --project="$PROJECT_ID" --location="$REGION" > /dev/null 2>&1 \
  || gcloud artifacts repositories create "$AR_REPO" --project="$PROJECT_ID" --location="$REGION" \
       --repository-format=docker --description="Better Bettor container images"

echo "Service account bettor-trainer, which training jobs and pipeline steps run as..."
gcloud iam service-accounts describe "$TRAINER_SA" --project="$PROJECT_ID" > /dev/null 2>&1 \
  || gcloud iam service-accounts create bettor-trainer --project="$PROJECT_ID" --display-name="Bettor trainer"
retry gcloud storage buckets add-iam-policy-binding "gs://${ML_BUCKET}" \
  --member="serviceAccount:${TRAINER_SA}" --role=roles/storage.objectAdmin
# Retraining adds the app's current-season team-games, which the ETL keeps in this bucket
if gcloud storage buckets describe "gs://${APP_DATA_BUCKET}" > /dev/null 2>&1; then
  retry gcloud storage buckets add-iam-policy-binding "gs://${APP_DATA_BUCKET}" \
    --member="serviceAccount:${TRAINER_SA}" --role=roles/storage.objectViewer
fi
# Pipeline steps run as Vertex AI custom jobs under this account
retry gcloud projects add-iam-policy-binding "$PROJECT_ID" --condition=None \
  --member="serviceAccount:${TRAINER_SA}" --role=roles/aiplatform.user

echo "API keys in Secret Manager, readable only by bettor-trainer..."
add_secret wandb-api-key "Paste your W&B API key (from https://wandb.ai/authorize)"
add_secret cfbd-api-key "Paste your CFBD API key"

echo "Training data..."
gcloud storage cp --no-clobber "$DATA_FILE" "gs://${ML_BUCKET}/data/complete_df_2018_2025.csv"

echo "Letting Docker push to Artifact Registry with your gcloud login..."
gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

echo "Done. Next: bash scripts/run_pipeline.sh  (or bash scripts/train_vertex.sh for a training run alone)"
