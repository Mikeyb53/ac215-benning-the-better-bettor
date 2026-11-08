#!/usr/bin/env bash
# Build the trainer image, push it to Artifact Registry, and run it as a Vertex AI custom job.
# Usage: bash scripts/train_vertex.sh [extra train.py args]
#   bash scripts/train_vertex.sh                                   # gradient boosting, 2025 holdout
#   bash scripts/train_vertex.sh --model rf --n-estimators 200     # a random forest experiment
# Rerunning with the same image tag and arguments reproduces a run (same data, seed and code).
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
ML_BUCKET="${ML_BUCKET:-bettor-project-ml}"
AR_REPO="${AR_REPO:-better-bettor}"
MACHINE_TYPE="${MACHINE_TYPE:-n1-standard-4}"
DATA_URI="${DATA_URI:-gs://${ML_BUCKET}/data/complete_df_2018_2025.csv}"
TRAINER_SA="bettor-trainer@${PROJECT_ID}.iam.gserviceaccount.com"
TAG="${TAG:-$(git rev-parse --short HEAD)}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/trainer:${TAG}"
RUN_ID="$(date -u +%Y%m%d-%H%M%S)"

if ! git diff --quiet HEAD -- .; then
  echo "Warning: uncommitted changes in $(pwd); image ${TAG} won't match that commit exactly." >&2
fi

docker build --build-arg GIT_SHA="$TAG" -t "$IMAGE" .
docker push "$IMAGE"

# Vertex AI takes the container's arguments as one comma-separated list
ARGS="--data-uri=${DATA_URI},--output-dir=gs://${ML_BUCKET}/models/${RUN_ID}"
ARGS+=",--wandb-secret=projects/${PROJECT_ID}/secrets/wandb-api-key/versions/latest"
for a in "$@"; do ARGS+=",${a}"; done

gcloud ai custom-jobs create --project="$PROJECT_ID" --region="$REGION" \
  --display-name="cfb-trainer-${RUN_ID}" --service-account="$TRAINER_SA" \
  --worker-pool-spec="machine-type=${MACHINE_TYPE},replica-count=1,container-image-uri=${IMAGE}" \
  --args="$ARGS"

echo "Submitted. Model files will land in gs://${ML_BUCKET}/models/${RUN_ID}/"
echo "Follow it in the console (Vertex AI > Training > Custom jobs) or with:"
echo "  gcloud ai custom-jobs list --project=${PROJECT_ID} --region=${REGION}"
