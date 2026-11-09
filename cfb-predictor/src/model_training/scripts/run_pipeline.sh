#!/usr/bin/env bash
# Build the trainer image, push it to Artifact Registry, then compile and submit the Vertex AI
# Pipeline (prepare -> train -> backtest -> evaluate) that runs every step in that image.
# Usage: bash scripts/run_pipeline.sh [extra pipeline.py args]
#   bash scripts/run_pipeline.sh                          # gradient boosting, backtest 2025, promote if better
#   bash scripts/run_pipeline.sh --no-promote             # a dry run: evaluate but leave production alone
#   bash scripts/run_pipeline.sh --model rf --n-estimators 200
# Needs uv on this machine (https://docs.astral.sh/uv/) for the pipeline SDKs.
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
ML_BUCKET="${ML_BUCKET:-bettor-project-ml}"
AR_REPO="${AR_REPO:-better-bettor}"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/trainer:${TAG}"

if ! git diff --quiet HEAD -- .; then
  echo "Warning: uncommitted changes in $(pwd); image ${TAG} won't match that commit exactly." >&2
fi

docker build --build-arg GIT_SHA="$TAG" -t "$IMAGE" .
docker push "$IMAGE"

# Python 3.12: uv would otherwise pick the newest Python, and scikit-learn 1.6.1 has no wheels for it
uv run --python 3.12 --frozen --group pipeline python pipeline.py --image "$IMAGE" \
  --project "$PROJECT_ID" --region "$REGION" --bucket "$ML_BUCKET" "$@"
