# Shared by setup_gke.sh, deploy_gke.sh and gke_shell.sh (sourced, not run).
# Runs commands inside the deployment container (deployment/Dockerfile) with the repository at /app
# and your gcloud login mounted, so Pulumi, kubectl and the GKE auth plugin need no install here.
PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
STACK="${STACK:-dev}"
STATE_BUCKET="${STATE_BUCKET:-${PROJECT_ID}-pulumi}"
KMS_KEY="gcpkms://projects/${PROJECT_ID}/locations/global/keyRings/pulumi/cryptoKeys/state"
DEPLOYER_IMAGE="bettor-deployer"

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# Your gcloud login: %APPDATA%\gcloud on Windows, ~/.config/gcloud elsewhere.
if [ -n "${APPDATA:-}" ] && [ -d "${APPDATA}/gcloud" ]; then
  GCLOUD_DIR="$(cygpath -m "${APPDATA}/gcloud" 2>/dev/null || echo "${APPDATA}/gcloud")"
  REPO_MOUNT="$(cygpath -m "$REPO_DIR" 2>/dev/null || echo "$REPO_DIR")"
else
  GCLOUD_DIR="${HOME}/.config/gcloud"
  REPO_MOUNT="$REPO_DIR"
fi

if [ ! -f "${GCLOUD_DIR}/application_default_credentials.json" ]; then
  echo "No application-default credentials in ${GCLOUD_DIR}. Run this once, then try again:" >&2
  echo "  gcloud auth application-default login" >&2
  exit 1
fi

build_deployer() {
  docker build -q -t "$DEPLOYER_IMAGE" "${REPO_DIR}/cfb-predictor/deployment" > /dev/null
}

# deployer <command...>: run a command in the deployment container. -t only when there's a terminal.
# The gcloud folder is copied into the container's own (writable) config, so nothing is written back.
deployer() {
  local tty=()
  [ -t 0 ] && [ -t 1 ] && tty=(-it)
  # MSYS_NO_PATHCONV: Git Bash would otherwise rewrite the container paths below into Windows paths.
  MSYS_NO_PATHCONV=1 docker run --rm "${tty[@]}" \
    -v "${REPO_MOUNT}:/app" \
    -v "${GCLOUD_DIR}:/gcloud-host:ro" \
    -v bettor-deployer-venv:/app/cfb-predictor/deployment/gke/.venv \
    -e GOOGLE_APPLICATION_CREDENTIALS=/root/.config/gcloud/application_default_credentials.json \
    -e CLOUDSDK_CORE_PROJECT="$PROJECT_ID" \
    -e PULUMI_BACKEND_URL="gs://${STATE_BUCKET}" \
    -e IMAGE_TAG="${TAG:-}" \
    -e STACK="$STACK" \
    -w /app/cfb-predictor/deployment/gke \
    "$DEPLOYER_IMAGE" \
    bash -c 'mkdir -p /root/.config && cp -r /gcloud-host /root/.config/gcloud && exec "$@"' bash "$@"
}
