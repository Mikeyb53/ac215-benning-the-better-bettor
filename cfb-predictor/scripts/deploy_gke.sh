#!/usr/bin/env bash
# Build the four images, push them to Artifact Registry and deploy everything to GKE with Pulumi.
# The first run creates the Autopilot cluster (about 10 minutes); later runs update it in place.
# Usage (from cfb-predictor/, as yourself, after scripts/setup_gke.sh):
#   bash scripts/deploy_gke.sh              build, push and deploy the current commit
#   SKIP_BUILD=1 bash scripts/deploy_gke.sh deploy images already pushed for this commit
#   bash scripts/deploy_gke.sh destroy      delete the cluster and everything in it (stops the billing)
set -euo pipefail
cd "$(dirname "$0")/.."
AR_REPO="${AR_REPO:-better-bettor}"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
source scripts/gke_common.sh

build_deployer

if [ "${1:-}" = destroy ]; then
  deployer pulumi destroy --stack "$STACK" --yes
  exit 0
fi

if ! git diff --quiet HEAD -- src frontend; then
  echo "Warning: uncommitted changes in src or frontend; images tagged ${TAG} won't match that commit exactly." >&2
fi

image() { echo "${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/$1:${TAG}"; }
if [ -z "${SKIP_BUILD:-}" ]; then
  # The same image names as the Cloud Run deployment, so both can run the same build.
  for pair in bettor-etl:src/etl_worker bettor-regression:src/regression_service \
              bettor-orchestrator:src/orchestrator bettor-web:frontend; do
    name="${pair%%:*}"; folder="${pair#*:}"
    docker build -t "$(image "$name")" "$folder"
    docker push "$(image "$name")"
  done
fi

deployer pulumi up --stack "$STACK" --yes --skip-preview
APP_URL="$(deployer pulumi stack output app_url --stack "$STACK" | tr -d '\r')"
echo "Deployed ${TAG}. Checking ${APP_URL} ..."
curl -fsS --max-time 60 "${APP_URL}/api/health" && echo
echo "Open ${APP_URL}/ for the app. On a new cluster the vector store starts empty: click Refresh data once."
