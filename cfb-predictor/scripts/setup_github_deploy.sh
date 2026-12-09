#!/usr/bin/env bash
# One-time setup for continuous deployment from GitHub Actions (rerunnable).
# Lets the deploy and retrain workflows (.github/workflows/cfb-predictor-deploy.yml and
# cfb-predictor-retrain.yml) act as a deployer service
# account through Workload Identity Federation: GitHub's short-lived OIDC token is exchanged for
# Google credentials, so no service-account key is created or stored in GitHub.
# Run after setup_cloud_run.sh and setup_gke.sh, as a project owner, from cfb-predictor/:
#   bash scripts/setup_github_deploy.sh
# It trusts the fork and the team repository by default. GITHUB_REPOS replaces that list, and a
# rerun rewrites the provider's condition from it, so list every repository that should keep
# deploying (a repository left out is locked out).
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
# owner/name, space-separated
GITHUB_REPOS="${GITHUB_REPOS:-Mikeyb53/ac215-benning-the-better-bettor leewaylee365/ac215-benning-the-better-bettor}"
STATE_BUCKET="${STATE_BUCKET:-${PROJECT_ID}-pulumi}"
ML_BUCKET="${ML_BUCKET:-${PROJECT_ID}-ml}"
POOL=github
PROVIDER=github
DEPLOYER=bettor-deployer
DEPLOYER_SA="${DEPLOYER}@${PROJECT_ID}.iam.gserviceaccount.com"
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"

retry() { for i in 1 2 3 4 5; do "$@" > /dev/null && return 0; sleep 10; done; "$@"; }  # new accounts take a moment

gcloud services enable iamcredentials.googleapis.com sts.googleapis.com --project="$PROJECT_ID"

# --- The identity pool and GitHub provider, limited to the listed repositories -------------------
gcloud iam workload-identity-pools describe "$POOL" --location=global --project="$PROJECT_ID" > /dev/null 2>&1 \
  || gcloud iam workload-identity-pools create "$POOL" --location=global --project="$PROJECT_ID" \
       --display-name="GitHub Actions"

condition="assertion.repository in [$(printf "'%s'," $GITHUB_REPOS | sed 's/,$//')]"
provider_args=(--location=global --project="$PROJECT_ID" --workload-identity-pool="$POOL"
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref"
  --attribute-condition="$condition")
if gcloud iam workload-identity-pools providers describe "$PROVIDER" --location=global \
     --project="$PROJECT_ID" --workload-identity-pool="$POOL" > /dev/null 2>&1; then
  gcloud iam workload-identity-pools providers update-oidc "$PROVIDER" "${provider_args[@]}"
else
  gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" "${provider_args[@]}" \
    --display-name="GitHub" --issuer-uri="https://token.actions.githubusercontent.com"
fi

# --- The deployer account and what it may do ------------------------------------------------------
gcloud iam service-accounts describe "$DEPLOYER_SA" --project="$PROJECT_ID" > /dev/null 2>&1 \
  || gcloud iam service-accounts create "$DEPLOYER" --project="$PROJECT_ID" \
       --display-name="Bettor deployer (GitHub Actions)"

for role in \
  roles/run.admin \
  roles/artifactregistry.writer \
  roles/container.admin \
  roles/iam.serviceAccountUser \
  roles/secretmanager.secretAccessor \
  roles/secretmanager.viewer \
  roles/serviceusage.serviceUsageAdmin \
  roles/aiplatform.user; do
  # run.admin + serviceAccountUser: deploy Cloud Run services that run as the app's accounts
  #   (run.admin also lets the retrain workflow call the private ETL service)
  # aiplatform.user + serviceAccountUser: submit the retraining pipeline to run as bettor-trainer
  # artifactregistry.writer: push images; container.admin: create and update the GKE cluster
  # secretmanager.*: Pulumi copies the app's secrets into the cluster; the Cloud Run script checks which exist
  # serviceUsageAdmin: Pulumi keeps the GKE API enabled
  retry gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:${DEPLOYER_SA}" \
    --role="$role" --condition=None
done
# Pulumi links each app's Kubernetes account to its Google account, which needs IAM rights on those
# three accounts only, not project-wide.
for account in bettor-orchestrator bettor-etl bettor-regression; do
  retry gcloud iam service-accounts add-iam-policy-binding "${account}@${PROJECT_ID}.iam.gserviceaccount.com" \
    --project="$PROJECT_ID" --member="serviceAccount:${DEPLOYER_SA}" --role=roles/iam.serviceAccountAdmin
done
retry gcloud storage buckets add-iam-policy-binding "gs://${STATE_BUCKET}" \
  --member="serviceAccount:${DEPLOYER_SA}" --role=roles/storage.objectAdmin          # Pulumi's state
retry gcloud kms keys add-iam-policy-binding state --keyring=pulumi --location=global --project="$PROJECT_ID" \
  --member="serviceAccount:${DEPLOYER_SA}" --role=roles/cloudkms.cryptoKeyEncrypterDecrypter   # state secrets
# Retraining: read the pipeline's decision, and let the Vertex AI SDK check that the pipeline-root
# bucket belongs to this project (it reads the bucket's metadata before submitting)
for role in roles/storage.objectViewer roles/storage.legacyBucketReader; do
  retry gcloud storage buckets add-iam-policy-binding "gs://${ML_BUCKET}" \
    --member="serviceAccount:${DEPLOYER_SA}" --role="$role"
done

# --- Let workflows in the listed repositories act as the deployer --------------------------------
for repo in $GITHUB_REPOS; do
  retry gcloud iam service-accounts add-iam-policy-binding "$DEPLOYER_SA" --project="$PROJECT_ID" \
    --role=roles/iam.workloadIdentityUser \
    --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/attribute.repository/${repo}"
done

# --- The workflow's settings: not secrets, so repository variables --------------------------------
PROVIDER_NAME="projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL}/providers/${PROVIDER}"
for repo in $GITHUB_REPOS; do
  if command -v gh > /dev/null && gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo "$repo" --body "$PROVIDER_NAME" 2> /dev/null \
     && gh variable set GCP_DEPLOYER_SA --repo "$repo" --body "$DEPLOYER_SA"; then
    echo "Set the workflow variables on ${repo}."
  else
    # Fine: the workflow has these values built in (its env: WIF_PROVIDER, DEPLOYER_SA); the
    # variables only override them, e.g. for another Google project.
    echo "Did not set the optional variables on ${repo} (needs admin rights); the workflow's defaults apply."
  fi
done
echo "Done. Optional, on repositories you own: set the variable GKE_ENABLED to true while the GKE"
echo "cluster should follow main. Otherwise deploy to GKE with Run workflow on the Actions tab."
