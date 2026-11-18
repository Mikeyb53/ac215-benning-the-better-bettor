#!/usr/bin/env bash
# One-time Google Cloud setup for running the app on Cloud Run. Run it as yourself (not the VM's
# service account) after src/model_training/scripts/setup_gcp.sh, which creates the Artifact
# Registry repository, the ML bucket and the cfbd-api-key secret.
# Safe to rerun: each step skips what already exists, so a rerun only adds what's missing.
# Usage: bash scripts/setup_cloud_run.sh            (override the defaults below with env vars)
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
DATA_BUCKET="${DATA_BUCKET:-bettor-project-app-data}"     # replaces the cfb_data Docker volume
ML_BUCKET="${ML_BUCKET:-bettor-project-ml}"               # production/ holds the promoted model
PLANS_BUCKET="${PLANS_BUCKET:-bettor-project-weekly-plans}"
ORCHESTRATOR_SA="bettor-orchestrator@${PROJECT_ID}.iam.gserviceaccount.com"
ETL_SA="bettor-etl@${PROJECT_ID}.iam.gserviceaccount.com"
REGRESSION_SA="bettor-regression@${PROJECT_ID}.iam.gserviceaccount.com"

# Retry a command a few times: a new service account takes up to a minute to be usable in IAM
retry() {
  for attempt in 1 2 3 4 5 6; do
    if "$@" > /dev/null; then return 0; fi
    echo "  not ready yet, retrying in 15s ($attempt/6)..."
    sleep 15
  done
  "$@" > /dev/null
}

add_account() {
  gcloud iam service-accounts describe "$1@${PROJECT_ID}.iam.gserviceaccount.com" --project="$PROJECT_ID" > /dev/null 2>&1 \
    || gcloud iam service-accounts create "$1" --project="$PROJECT_ID" --display-name="$2"
}

grant_bucket() {     # bucket, service account, role
  retry gcloud storage buckets add-iam-policy-binding "gs://$1" \
    --member="serviceAccount:$2" --role="$3"
}

add_secret() {       # secret name, prompt
  if gcloud secrets describe "$1" --project="$PROJECT_ID" > /dev/null 2>&1; then
    echo "  secret $1 already exists"
  else
    local value
    read -rsp "$2 (input is hidden): " value && echo
    gcloud secrets create "$1" --project="$PROJECT_ID" --replication-policy=automatic
    printf '%s' "$value" | gcloud secrets versions add "$1" --project="$PROJECT_ID" --data-file=-
  fi
}

add_optional_secret() {   # secret name, prompt; an empty answer skips it
  if gcloud secrets describe "$1" --project="$PROJECT_ID" > /dev/null 2>&1; then
    echo "  secret $1 already exists"
  else
    local value
    read -rsp "$2 (input is hidden): " value && echo
    if [ -z "$value" ]; then echo "  skipped $1"; return 0; fi
    gcloud secrets create "$1" --project="$PROJECT_ID" --replication-policy=automatic
    printf '%s' "$value" | gcloud secrets versions add "$1" --project="$PROJECT_ID" --data-file=-
  fi
}

grant_secret() {     # secret name, service account
  retry gcloud secrets add-iam-policy-binding "$1" --project="$PROJECT_ID" \
    --member="serviceAccount:$2" --role=roles/secretmanager.secretAccessor
}

echo "Enabling the Cloud Run API..."
gcloud services enable run.googleapis.com --project="$PROJECT_ID"

echo "Bucket gs://${DATA_BUCKET} for the season stats the services share..."
gcloud storage buckets describe "gs://${DATA_BUCKET}" > /dev/null 2>&1 \
  || gcloud storage buckets create "gs://${DATA_BUCKET}" --project="$PROJECT_ID" --location="$REGION" \
       --uniform-bucket-level-access --public-access-prevention

echo "One service account per service, each with only what it needs..."
add_account bettor-orchestrator "Bettor orchestrator (Cloud Run)"
add_account bettor-etl "Bettor ETL worker (Cloud Run)"
add_account bettor-regression "Bettor regression service (Cloud Run)"
add_account bettor-web "Bettor web app (Cloud Run)"      # no roles: it serves files and calls the public API

grant_bucket "$DATA_BUCKET" "$ETL_SA" roles/storage.objectAdmin          # writes complete_df.csv
grant_bucket "$DATA_BUCKET" "$REGRESSION_SA" roles/storage.objectViewer
grant_bucket "$DATA_BUCKET" "$ORCHESTRATOR_SA" roles/storage.objectViewer
grant_bucket "$ML_BUCKET" "$REGRESSION_SA" roles/storage.objectViewer    # the promoted model
grant_bucket "$ML_BUCKET" "$ORCHESTRATOR_SA" roles/storage.objectViewer  # calibration.json
grant_bucket "$PLANS_BUCKET" "$ORCHESTRATOR_SA" roles/storage.objectAdmin  # plans and the vector snapshot

echo "API keys in Secret Manager..."
add_secret anthropic-api-key "Paste your Anthropic API key"
add_secret app-access-code "Choose the access code you'll give the teaching staff"
grant_secret anthropic-api-key "$ORCHESTRATOR_SA"
grant_secret app-access-code "$ORCHESTRATOR_SA"
grant_secret cfbd-api-key "$ETL_SA"
add_optional_secret exa-api-key "Optional: paste an Exa API key for recent team news, or press Enter to skip"
if gcloud secrets describe exa-api-key --project="$PROJECT_ID" > /dev/null 2>&1; then
  grant_secret exa-api-key "$ORCHESTRATOR_SA"
fi

echo "Done. Next: bash scripts/deploy_cloud_run.sh"
