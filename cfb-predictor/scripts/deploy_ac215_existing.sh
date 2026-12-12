#!/usr/bin/env bash
# Release images to existing ac215 services without replacing their runtime configuration.
set -euo pipefail

[[ "${PROJECT_ID:-}" == ac215-l3d-labs && "${REGION:-}" == us-east1 ]] || {
  echo "This release only targets ac215-l3d-labs in us-east1." >&2; exit 1;
}
: "${AR_REPO:?Set AC215_AR_REPO to the existing Artifact Registry repository}"
: "${DEPLOYER_SA:?Set AC215_DEPLOYER_SA to the deployer service account}"
: "${FEDERATED_CREDENTIALS_FILE:?Set the direct WIF credentials file for health checks}"
: "${RELEASE_ID:?Set a unique release ID}"
: "${RELEASE_SHA:?Set the full release commit SHA}"
[[ "$RELEASE_ID" =~ ^[0-9]+-[0-9]+$ && "$RELEASE_SHA" =~ ^[0-9a-f]{40}$ ]] || {
  echo "Invalid release ID or commit SHA." >&2; exit 1;
}
[[ "$AR_REPO" =~ ^[a-z][a-z0-9-]*$ ]] || { echo "Invalid registry name." >&2; exit 1; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
[[ "$(git -C "$ROOT" rev-parse HEAD)" == "$RELEASE_SHA" ]] || {
  echo "The checkout does not match the release SHA." >&2; exit 1;
}
if [[ -n "$(git -C "$ROOT" status --porcelain --untracked-files=all -- . ':(exclude)/gha-creds-*.json')" ]]; then
  echo "Refusing to release a dirty checkout." >&2; exit 1
fi

services=(market-intel bettor-etl bettor-regression bettor-orchestrator bettor-web)
contexts=(market-intelligence cfb-predictor/src/etl_worker cfb-predictor/src/regression_service
          cfb-predictor/src/orchestrator cfb-predictor/frontend)
registry="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}"
stage_tag="ci-${RELEASE_ID}"
old_revision=()
service_url=()
image_digest=()
new_revision=()

describe() {
  gcloud run services describe "$1" --project="$PROJECT_ID" --region="$REGION" --format=json
}

for i in "${!services[@]}"; do
  service="${services[$i]}"
  spec="$(describe "$service")"
  service_url[$i]="$(jq -er '.status.url' <<< "$spec")"
  old_revision[$i]="$(jq -er '
    [.status.traffic[] | select((.percent // 0) > 0)] as $active |
    if ($active | length) == 1 and $active[0].percent == 100
    then ($active[0].revisionName // .status.latestReadyRevisionName)
    else error("Expected exactly one revision receiving 100% of traffic") end
  ' <<< "$spec")"
  echo "$service: current revision ${old_revision[$i]}"
done

gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
for i in "${!services[@]}"; do
  service="${services[$i]}"
  image="${registry}/${service}:${RELEASE_SHA}-${RELEASE_ID}"
  docker build --platform=linux/amd64 -t "$image" "$ROOT/${contexts[$i]}"
  docker push "$image"
  image_digest[$i]="$(docker image inspect --format '{{index .RepoDigests 0}}' "$image")"
  [[ "${image_digest[$i]}" == "${registry}/${service}@sha256:"* ]] || {
    echo "Missing pushed digest for $service." >&2; exit 1;
  }
done

for i in "${!services[@]}"; do
  service="${services[$i]}"
  gcloud run deploy "$service" --project="$PROJECT_ID" --region="$REGION" \
    --image="${image_digest[$i]}" --no-traffic --tag="$stage_tag" --quiet
  spec="$(describe "$service")"
  new_revision[$i]="$(jq -er --arg tag "$stage_tag" \
    '.status.traffic[] | select(.tag == $tag) | .revisionName' <<< "$spec")"
  stage_url="$(jq -er --arg tag "$stage_tag" \
    '.status.traffic[] | select(.tag == $tag) | .url' <<< "$spec")"
  if [[ "$service" == bettor-web ]]; then
    curl -fsS --retry 3 --max-time 30 "${stage_url}/api/status" > /dev/null
  elif [[ "$service" == bettor-orchestrator ]]; then
    curl -fsS --retry 3 --max-time 30 "${stage_url}/health" > /dev/null
  else
    token="$(CLOUDSDK_AUTH_CREDENTIAL_FILE_OVERRIDE="$FEDERATED_CREDENTIALS_FILE" \
      gcloud auth print-identity-token --impersonate-service-account="$DEPLOYER_SA" --include-email \
      --audiences="${service_url[$i]}")"
    curl -fsS --retry 3 --max-time 30 -H "Authorization: Bearer $token" "${stage_url}/health" > /dev/null
    unset token
  fi
  echo "$service: staged and health-checked ${new_revision[$i]}"
done

for i in "${!services[@]}"; do
  service="${services[$i]}"
  spec="$(describe "$service")"
  current="$(jq -er '
    [.status.traffic[] | select((.percent // 0) > 0)] as $active |
    if ($active | length) == 1 and $active[0].percent == 100
    then ($active[0].revisionName // .status.latestReadyRevisionName)
    else error("Production traffic changed during staging") end
  ' <<< "$spec")"
  [[ "$current" == "${old_revision[$i]}" ]] || {
    echo "$service traffic changed during staging; stop and inspect before continuing." >&2; exit 1;
  }
  gcloud run services update-traffic "$service" --project="$PROJECT_ID" --region="$REGION" \
    --to-revisions="${new_revision[$i]}=100" --quiet
  echo "$service: promoted ${new_revision[$i]}; rollback: ${old_revision[$i]}"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    echo "- ${service}: \`${new_revision[$i]}\` (${image_digest[$i]}); rollback \`${old_revision[$i]}\`" >> "$GITHUB_STEP_SUMMARY"
  fi
  gcloud run services update-traffic "$service" --project="$PROJECT_ID" --region="$REGION" \
    --remove-tags="$stage_tag" --quiet
done
