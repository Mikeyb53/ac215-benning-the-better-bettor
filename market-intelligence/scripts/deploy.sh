#!/usr/bin/env bash
# Build and deploy the market-intel service (API + dashboard + worker) to Cloud Run.
# Usage: scripts/deploy.sh   (run from anywhere; override defaults via env vars)
# Set ALLOW_UNAUTHENTICATED=true to expose the service publicly (OAuth still
# gates the API). Default is IAM-only (use `gcloud run services proxy`).
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-l3d-labs}"
PROJECT_NUMBER="${PROJECT_NUMBER:-473303516748}"
REGION="${REGION:-us-east1}"
SERVICE="${SERVICE:-market-intel}"
AR_REPO="${AR_REPO:-market-intel}"
RUNTIME_SA="${RUNTIME_SA:-market-intel-runtime-648@${PROJECT_ID}.iam.gserviceaccount.com}"
CLOUD_SQL_INSTANCE="${CLOUD_SQL_INSTANCE:-${PROJECT_ID}:us-east1:l3d-labs-database}"
DATABASE_NAME="${DATABASE_NAME:-bettor_db}"
DATABASE_USER="${DATABASE_USER:-market-intel-runtime-648@${PROJECT_ID}.iam}"
CONTENT_BUCKET="${CONTENT_BUCKET:-mega-pipeline-l3d-bucket}"
RAG_CORPUS_RESOURCE_NAME="${RAG_CORPUS_RESOURCE_NAME:-projects/${PROJECT_NUMBER}/locations/us-west1/ragCorpora/6917529027641081856}"
OAUTH_CLIENT_ID="${OAUTH_CLIENT_ID:-473303516748-vmdmqcaim4ev1cuo547849p9eb0indvn.apps.googleusercontent.com}"
TEAM_ALLOWLIST="${TEAM_ALLOWLIST:-lil658@g.harvard.edu,dsingh@college.harvard.edu,mib3657@g.harvard.edu,raima_afra@g.harvard.edu}"
TASKS_LOCATION="${TASKS_LOCATION:-us-east1}"
TASKS_QUEUE="${TASKS_QUEUE:-market-intel-processing}"
TASKS_MAX_ATTEMPTS="${TASKS_MAX_ATTEMPTS:-5}"
TASKS_MIN_BACKOFF="${TASKS_MIN_BACKOFF:-10s}"
TASKS_MAX_BACKOFF="${TASKS_MAX_BACKOFF:-300s}"
TASKS_MAX_DOUBLINGS="${TASKS_MAX_DOUBLINGS:-4}"
GEMINI_MODEL="${GEMINI_MODEL:-gemini-2.5-flash}"
GOOGLE_CLOUD_REGION="${GOOGLE_CLOUD_REGION:-us-east1}"
ALLOW_UNAUTHENTICATED="${ALLOW_UNAUTHENTICATED:-false}"
GAME_REPLAY_FINAL_WINDOW_MINUTES="${GAME_REPLAY_FINAL_WINDOW_MINUTES:-10}"
GAME_REPLAY_CAPTURE_LIMIT="${GAME_REPLAY_CAPTURE_LIMIT:-25}"
GAME_REPLAY_WORKER_RUNS="${GAME_REPLAY_WORKER_RUNS:-2}"

# Deterministic Cloud Run URL; also the OIDC audience for Cloud Tasks.
SERVICE_URL="https://${SERVICE}-${PROJECT_NUMBER}.${REGION}.run.app"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/${SERVICE}:${IMAGE_TAG:-$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}"
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [[ "${ALLOW_UNAUTHENTICATED}" == "true" ]]; then
  AUTH_FLAG="--allow-unauthenticated"
else
  AUTH_FLAG="--no-allow-unauthenticated"
fi

echo "Building ${IMAGE}"
gcloud builds submit "${APP_DIR}" --project "${PROJECT_ID}" --tag "${IMAGE}"

# '^|^' makes '|' the pair delimiter so commas and '@' in values (emails) survive.
ENV_VARS="^|^GOOGLE_CLOUD_PROJECT=${PROJECT_ID}"
ENV_VARS+="|GOOGLE_CLOUD_REGION=${GOOGLE_CLOUD_REGION}"
ENV_VARS+="|GEMINI_MODEL=${GEMINI_MODEL}"
ENV_VARS+="|RAG_CORPUS_RESOURCE_NAME=${RAG_CORPUS_RESOURCE_NAME}"
ENV_VARS+="|CONTENT_BUCKET=${CONTENT_BUCKET}"
ENV_VARS+="|TEAM_ALLOWLIST=${TEAM_ALLOWLIST}"
ENV_VARS+="|OAUTH_CLIENT_ID=${OAUTH_CLIENT_ID}"
ENV_VARS+="|CLOUD_SQL_INSTANCE=${CLOUD_SQL_INSTANCE}"
ENV_VARS+="|DATABASE_NAME=${DATABASE_NAME}"
ENV_VARS+="|DATABASE_USER=${DATABASE_USER}"
ENV_VARS+="|TASKS_LOCATION=${TASKS_LOCATION}"
ENV_VARS+="|TASKS_QUEUE=${TASKS_QUEUE}"
ENV_VARS+="|TASK_MAX_ATTEMPTS=${TASKS_MAX_ATTEMPTS}"
ENV_VARS+="|TASK_TARGET_URL=${SERVICE_URL}/tasks/process"
ENV_VARS+="|TASK_OIDC_AUDIENCE=${SERVICE_URL}"
ENV_VARS+="|TASK_SERVICE_ACCOUNT=${RUNTIME_SA}"
ENV_VARS+="|GAME_REPLAY_FINAL_WINDOW_MINUTES=${GAME_REPLAY_FINAL_WINDOW_MINUTES}"
ENV_VARS+="|GAME_REPLAY_CAPTURE_LIMIT=${GAME_REPLAY_CAPTURE_LIMIT}"
ENV_VARS+="|GAME_REPLAY_WORKER_RUNS=${GAME_REPLAY_WORKER_RUNS}"

gcloud run deploy "${SERVICE}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --image "${IMAGE}" \
  --service-account "${RUNTIME_SA}" \
  --add-cloudsql-instances "${CLOUD_SQL_INSTANCE}" \
  --update-env-vars "${ENV_VARS}" \
  "${AUTH_FLAG}"

# Bound Cloud Tasks retries; the worker marks the report failed on the last attempt.
gcloud tasks queues update "${TASKS_QUEUE}" \
  --project "${PROJECT_ID}" \
  --location "${TASKS_LOCATION}" \
  --max-attempts "${TASKS_MAX_ATTEMPTS}" \
  --min-backoff "${TASKS_MIN_BACKOFF}" \
  --max-backoff "${TASKS_MAX_BACKOFF}" \
  --max-doublings "${TASKS_MAX_DOUBLINGS}"

echo "Deployed. Smoke test:"
if [[ "${ALLOW_UNAUTHENTICATED}" == "true" ]]; then
  curl -fsS "${SERVICE_URL}/health"; echo
else
  curl -fsS -H "Authorization: Bearer $(gcloud auth print-identity-token)" "${SERVICE_URL}/health" \
    || echo "IAM-only: ensure your account has roles/run.invoker, or use: gcloud run services proxy ${SERVICE} --region ${REGION} --project ${PROJECT_ID}"
  echo
fi

cat <<EOF
Reminder: ${SERVICE_URL} (and the legacy *.a.run.app URL, plus
http://localhost:8080 for the proxy) must be Authorized JavaScript origins on
the OAuth client for browser sign-in.
EOF
