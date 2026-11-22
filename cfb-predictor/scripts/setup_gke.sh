#!/usr/bin/env bash
# One-time setup for the GKE deployment (rerunnable). Run after scripts/setup_cloud_run.sh, whose
# service accounts, buckets and secrets the cluster reuses.
# Creates: the GKE and Cloud KMS APIs, a bucket for Pulumi's state, a KMS key that encrypts the
# secrets in that state, and the Pulumi stack with its settings.
# Usage (from cfb-predictor/, as yourself): bash scripts/setup_gke.sh
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gke_common.sh

gcloud services enable container.googleapis.com cloudkms.googleapis.com --project="$PROJECT_ID"

gcloud storage buckets describe "gs://${STATE_BUCKET}" > /dev/null 2>&1 \
  || gcloud storage buckets create "gs://${STATE_BUCKET}" --project="$PROJECT_ID" --location="$REGION" \
       --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://${STATE_BUCKET}" --versioning > /dev/null   # undo a bad state write

gcloud kms keyrings describe pulumi --location=global --project="$PROJECT_ID" > /dev/null 2>&1 \
  || gcloud kms keyrings create pulumi --location=global --project="$PROJECT_ID"
gcloud kms keys describe state --keyring=pulumi --location=global --project="$PROJECT_ID" > /dev/null 2>&1 \
  || gcloud kms keys create state --keyring=pulumi --location=global --purpose=encryption --project="$PROJECT_ID"

build_deployer
deployer bash -c "
  set -e
  pulumi stack select --create '$STACK' --secrets-provider='$KMS_KEY'
  pulumi config set gcp:project '$PROJECT_ID'
  pulumi config set gcp:region '$REGION'
  pulumi config get exaNews > /dev/null 2>&1 || pulumi config set exaNews \
    \$(gcloud secrets describe exa-api-key --project='$PROJECT_ID' > /dev/null 2>&1 && echo true || echo false)
  pulumi config
"
echo "Setup done. Commit cfb-predictor/deployment/gke/Pulumi.${STACK}.yaml, then deploy with: bash scripts/deploy_gke.sh"
