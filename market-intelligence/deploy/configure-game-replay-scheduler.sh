#!/usr/bin/env bash
# Explicit opt-in setup; this script is intentionally not called by deploy.sh.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?Set PROJECT_ID}"
REGION="${REGION:?Set Cloud Run and Scheduler region}"
SERVICE_URL="${SERVICE_URL:?Set the deployed Cloud Run service URL}"
TASK_SERVICE_ACCOUNT="${TASK_SERVICE_ACCOUNT:?Set the configured task OIDC service account}"
JOB_NAME="${GAME_REPLAY_SCHEDULER_JOB:-market-intel-game-replay}"
CAPTURE_LIMIT="${GAME_REPLAY_CAPTURE_LIMIT:-25}"
if [[ ! "${CAPTURE_LIMIT}" =~ ^[0-9]+$ ]] || ((CAPTURE_LIMIT < 1 || CAPTURE_LIMIT > 500)); then
  echo "GAME_REPLAY_CAPTURE_LIMIT must be an integer between 1 and 500." >&2
  exit 2
fi

gcloud scheduler jobs create http "${JOB_NAME}" \
  --project "${PROJECT_ID}" \
  --location "${REGION}" \
  --schedule "*/5 * * * *" \
  --time-zone "Etc/UTC" \
  --uri "${SERVICE_URL%/}/tasks/game-replay/tick" \
  --http-method POST \
  --headers "Content-Type=application/json" \
  --message-body "{\"capture_limit\":${CAPTURE_LIMIT}}" \
  --oidc-service-account-email "${TASK_SERVICE_ACCOUNT}" \
  --oidc-token-audience "${SERVICE_URL%/}" \
  --attempt-deadline 300s
