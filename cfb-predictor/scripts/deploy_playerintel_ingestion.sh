#!/usr/bin/env bash
set -euo pipefail

[[ "${PROJECT_ID:-}" == ac215-l3d-labs && "${REGION:-}" == us-east1 ]] || {
  echo "PlayerIntel ingestion is restricted to ac215-l3d-labs/us-east1." >&2; exit 1;
}
: "${EXPECTED_PLAYERINTEL_REVISION:?Expected promoted PlayerIntel revision is required}"
: "${EXPECTED_MI_IMAGE:?Expected release MI image is required}"

job="market-intel-playerintel-ingest"
schedule="market-intel-playerintel-ingest"
service="market-intel-playerintel"
runtime="market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com"
uri="https://run.googleapis.com/v2/projects/${PROJECT_ID}/locations/${REGION}/jobs/${job}:run"
trap 'status=$?; if (( status != 0 )); then echo "PlayerIntel ingestion setup failed after service promotion; production services may already be live. Check job executions and scheduler state before retrying." >&2; fi' EXIT

service_spec="$(gcloud run services describe "$service" --project="$PROJECT_ID" --region="$REGION" --format=json)"
revision="$(jq -er '
  [.status.traffic[] | select((.percent // 0) > 0)] |
  if length == 1 and .[0].percent == 100 then .[0].revisionName
  else error("PlayerIntel must have one revision receiving 100% of traffic") end
' <<< "$service_spec")"
[[ "$revision" == "$EXPECTED_PLAYERINTEL_REVISION" ]] || {
  echo "PlayerIntel traffic changed after release promotion." >&2; exit 1;
}
spec="$(gcloud run revisions describe "$revision" --project="$PROJECT_ID" --region="$REGION" --format=json)"
image="$(jq -er '.status.imageDigest | select(test("@sha256:[0-9a-f]{64}$"))' <<< "$spec")"
image_pattern="^${REGION}-docker[.]pkg[.]dev/${PROJECT_ID}/[a-z][a-z0-9-]*/market-intel@sha256:[0-9a-f]{64}$"
[[ "$image" =~ $image_pattern && "$EXPECTED_MI_IMAGE" =~ $image_pattern &&
   "${image%@sha256:*}" == "${EXPECTED_MI_IMAGE%@sha256:*}" ]] || {
  echo "PlayerIntel and release images must be immutable MI images in the same production registry repository." >&2; exit 1;
}
if [[ "$image" != "$EXPECTED_MI_IMAGE" ]]; then
  index="$(docker buildx imagetools inspect --raw "$EXPECTED_MI_IMAGE")" || {
    echo "Cannot inspect the approved MI image index." >&2; exit 1;
  }
  jq -e --arg digest "${image##*@}" '
    any(.manifests[]?; .digest == $digest and .platform.os == "linux" and .platform.architecture == "amd64")
  ' <<< "$index" >/dev/null || {
    echo "Promoted PlayerIntel image is not the linux/amd64 image in the approved release index." >&2; exit 1;
  }
fi
jq -e --arg runtime "$runtime" '.spec.serviceAccountName == $runtime' <<< "$spec" >/dev/null || {
  echo "PlayerIntel must use the approved shared runtime identity." >&2; exit 1;
}
env_vars="$(jq -er '
  .spec.containers[0].env as $env |
  ["CLOUD_SQL_INSTANCE", "DATABASE_NAME", "DATABASE_USER", "GOOGLE_CLOUD_PROJECT",
   "GOOGLE_CLOUD_REGION", "GEMINI_MODEL", "RAG_CORPUS_RESOURCE_NAME",
   "PLAYERINTEL_RAG_CORPUS", "PLAYERINTEL_RAG_BUCKET"] |
  map(. as $name | [$env[] | select(.name == $name) | .value] |
    if length == 1 and (.[0] | type == "string" and length > 0 and (contains("|") | not))
    then "\($name)=\(.[0])" else error("Missing or unsupported environment value: \($name)") end) |
  "^|^" + join("|")
' <<< "$spec")"
jq -e '
  [.spec.containers[0].env[] | select(.name == "RAG_CORPUS_RESOURCE_NAME") | .value][0] !=
  [.spec.containers[0].env[] | select(.name == "PLAYERINTEL_RAG_CORPUS") | .value][0]
' <<< "$spec" >/dev/null || { echo "PlayerIntel requires a separate RAG corpus." >&2; exit 1; }

scheduler_jobs="$(gcloud scheduler jobs list --project="$PROJECT_ID" --location="$REGION" --format=json)"
exists="$(jq -r --arg suffix "/jobs/$schedule" '[.[] | select(.name | endswith($suffix))] | length' <<< "$scheduler_jobs")"
if [[ "$exists" == 1 ]]; then
  state="$(jq -er --arg suffix "/jobs/$schedule" '.[] | select(.name | endswith($suffix)) | .state' <<< "$scheduler_jobs")"
  case "$state" in
    ENABLED) gcloud scheduler jobs pause "$schedule" --project="$PROJECT_ID" --location="$REGION" --quiet ;;
    PAUSED) ;;
    *) echo "Unexpected PlayerIntel scheduler state: $state" >&2; exit 1 ;;
  esac
elif [[ "$exists" != 0 ]]; then
  echo "Ambiguous PlayerIntel scheduler job." >&2; exit 1
fi

gcloud run jobs deploy "$job" --project="$PROJECT_ID" --region="$REGION" \
  --image="$image" --service-account="$runtime" \
  --command=python --args=-m,market_intelligence.services.playerintel.ingestion,ingest,--confirm-feed-permission \
  --set-env-vars="$env_vars" --tasks=1 --parallelism=1 --task-timeout=1200s \
  --max-retries=0 --memory=1Gi --cpu=1 --quiet
gcloud run jobs add-iam-policy-binding "$job" --project="$PROJECT_ID" --region="$REGION" \
  --member="serviceAccount:${runtime}" --role=roles/run.invoker --quiet

echo "Running PlayerIntel ingestion; the schedule remains paused until it succeeds."
gcloud run jobs execute "$job" --project="$PROJECT_ID" --region="$REGION" --wait --quiet

if [[ "$exists" == 1 ]]; then
  action=update
  header_flag=--update-headers=Content-Type=application/json
else
  action=create
  header_flag=--headers=Content-Type=application/json
fi
gcloud scheduler jobs "$action" http "$schedule" --project="$PROJECT_ID" --location="$REGION" \
  --schedule='0 */6 * * *' --time-zone=Etc/UTC --uri="$uri" --http-method=POST \
  --oauth-service-account-email="$runtime" --oauth-token-scope=https://www.googleapis.com/auth/cloud-platform \
  "$header_flag" --message-body='{}' \
  --max-retry-attempts=0 --max-retry-duration=0s --attempt-deadline=60s --quiet
if [[ "$exists" == 1 ]]; then
  gcloud scheduler jobs resume "$schedule" --project="$PROJECT_ID" --location="$REGION" --quiet
fi
echo "PlayerIntel ingestion is scheduled every six hours UTC."
