#!/usr/bin/env bash
# One-time Google Cloud setup for Vertex AI training. Run it as yourself (not the VM's
# service account), e.g. on the VM after `gcloud auth login`, or in Cloud Shell.
# Usage: bash scripts/setup_gcp.sh            (override the defaults below with env vars)
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
ML_BUCKET="${ML_BUCKET:-bettor-project-ml}"
AR_REPO="${AR_REPO:-better-bettor}"
TRAINER_SA="bettor-trainer@${PROJECT_ID}.iam.gserviceaccount.com"
DATA_FILE="$(dirname "$0")/../../../training/complete_df.csv"

echo "Enabling APIs..."
gcloud services enable aiplatform.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com --project="$PROJECT_ID"

echo "Creating bucket gs://${ML_BUCKET} for training data and models..."
gcloud storage buckets create "gs://${ML_BUCKET}" --project="$PROJECT_ID" --location="$REGION" \
  --uniform-bucket-level-access --public-access-prevention

echo "Creating Artifact Registry repository ${AR_REPO} for the trainer image..."
gcloud artifacts repositories create "$AR_REPO" --project="$PROJECT_ID" --location="$REGION" \
  --repository-format=docker --description="Better Bettor container images"

echo "Creating the bettor-trainer service account the Vertex AI job runs as..."
gcloud iam service-accounts create bettor-trainer --project="$PROJECT_ID" --display-name="Bettor trainer"
gcloud storage buckets add-iam-policy-binding "gs://${ML_BUCKET}" \
  --member="serviceAccount:${TRAINER_SA}" --role=roles/storage.objectAdmin

echo "Storing your W&B API key in Secret Manager (from https://wandb.ai/authorize)..."
read -rsp "Paste your W&B API key (input is hidden): " WANDB_API_KEY && echo
gcloud secrets create wandb-api-key --project="$PROJECT_ID" --replication-policy=automatic
printf '%s' "$WANDB_API_KEY" | gcloud secrets versions add wandb-api-key --project="$PROJECT_ID" --data-file=-
unset WANDB_API_KEY
gcloud secrets add-iam-policy-binding wandb-api-key --project="$PROJECT_ID" \
  --member="serviceAccount:${TRAINER_SA}" --role=roles/secretmanager.secretAccessor

echo "Uploading the 2018-2025 training data..."
gcloud storage cp "$DATA_FILE" "gs://${ML_BUCKET}/data/complete_df_2018_2025.csv"

echo "Letting Docker push to Artifact Registry with your gcloud login..."
gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet

echo "Done. Next: bash scripts/train_vertex.sh"
