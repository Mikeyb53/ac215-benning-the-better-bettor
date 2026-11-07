#!/usr/bin/env bash
# Production monitoring for the Cloud Run app, on top of the logs Cloud Run already sends to
# Cloud Logging: log-based metrics, an email notification channel, an uptime check on the
# public /health endpoint, three alert policies and a dashboard. See docs/monitoring.md.
# Run it as yourself after scripts/deploy_cloud_run.sh. Safe to rerun: metrics are updated,
# and the channel, uptime check, policies and dashboard are skipped if they already exist.
# Usage: bash scripts/setup_monitoring.sh            (from cfb-predictor/)
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT_ID="${PROJECT_ID:-bettor-project}"
REGION="${REGION:-us-central1}"
CHANNEL_NAME="Better Bettor alerts"
API="https://monitoring.googleapis.com/v3/projects/${PROJECT_ID}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "Log-based metrics (counts of log entries, chartable and alertable)..."
metric() {       # name, description, filter
  if gcloud logging metrics describe "$1" --project="$PROJECT_ID" > /dev/null 2>&1; then
    gcloud logging metrics update "$1" --project="$PROJECT_ID" --description="$2" --log-filter="$3" > /dev/null
  else
    gcloud logging metrics create "$1" --project="$PROJECT_ID" --description="$2" --log-filter="$3"
  fi
}
RUN='resource.type="cloud_run_revision" AND resource.labels.service_name:"bettor-"'
metric bettor_server_errors "5xx responses from any bettor service" "${RUN} AND httpRequest.status>=500"
metric bettor_cfbd_retries "CFBD requests that failed and were retried" "${RUN} AND jsonPayload.event=\"cfbd_retry\""
metric bettor_data_failures "CFBD scrapes or weekly slates that failed" \
  "${RUN} AND jsonPayload.event=(\"scrape_failed\" OR \"slate_failed\")"
metric bettor_llm_calls "LLM analyses (Anthropic API calls)" "${RUN} AND jsonPayload.event=\"llm_call\""
metric bettor_plans_locked "Weekly plans locked" "${RUN} AND jsonPayload.event=\"plan_locked\""

echo "Email notification channel..."
TOKEN="$(gcloud auth print-access-token)"
CHANNEL="$(curl -fsS -H "Authorization: Bearer ${TOKEN}" "${API}/notificationChannels" \
  | python3 -c "import json, sys; print(next((c['name'] for c in json.load(sys.stdin).get('notificationChannels', []) if c['displayName'] == '${CHANNEL_NAME}'), ''))")"
if [ -z "$CHANNEL" ]; then
  read -rp "Email address that should receive alerts: " EMAIL
  python3 -c "import json, sys; print(json.dumps({'type': 'email', 'displayName': sys.argv[1], 'labels': {'email_address': sys.argv[2]}}))" \
    "$CHANNEL_NAME" "$EMAIL" > "$WORK/channel.json"
  CHANNEL="$(curl -fsS -X POST -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" \
    --data @"$WORK/channel.json" "${API}/notificationChannels" | python3 -c "import json, sys; print(json.load(sys.stdin)['name'])")"
  echo "  created ${CHANNEL}"
else
  echo "  channel already exists: ${CHANNEL}"
fi

echo "Uptime check on the public /health endpoint (every 15 minutes, from several regions)..."
HOST="$(gcloud run services describe bettor-orchestrator --project="$PROJECT_ID" --region="$REGION" \
  --format='value(status.url)' | sed 's|https://||')"
CHECK="$(gcloud monitoring uptime list-configs --project="$PROJECT_ID" \
  --filter='displayName="bettor-orchestrator health"' --format='value(name)' | head -1)"
if [ -z "$CHECK" ]; then
  CHECK="$(gcloud monitoring uptime create "bettor-orchestrator health" --project="$PROJECT_ID" \
    --resource-type=uptime-url --resource-labels="host=${HOST},project_id=${PROJECT_ID}" \
    --protocol=https --path=/health --period=15 --timeout=60 --format='value(name)')"
fi
CHECK_ID="${CHECK##*/}"
echo "  uptime check ${CHECK_ID} on ${HOST}"

echo "Alert policies..."
policy() {       # display name, policy file
  if [ -n "$(gcloud monitoring policies list --project="$PROJECT_ID" --filter="displayName=\"$1\"" --format='value(name)')" ]; then
    echo "  policy \"$1\" already exists"
  else
    gcloud monitoring policies create --project="$PROJECT_ID" --policy-from-file="$2" > /dev/null
    echo "  created \"$1\""
  fi
}

cat > "$WORK/server_errors.json" <<EOF
{
  "displayName": "Better Bettor: server errors",
  "combiner": "OR",
  "conditions": [{
    "displayName": "A bettor service returned 5xx responses",
    "conditionThreshold": {
      "filter": "metric.type=\"logging.googleapis.com/user/bettor_server_errors\" AND resource.type=\"cloud_run_revision\"",
      "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_SUM",
                        "crossSeriesReducer": "REDUCE_SUM", "groupByFields": ["resource.label.service_name"]}],
      "comparison": "COMPARISON_GT", "thresholdValue": 0, "duration": "0s", "trigger": {"count": 1}
    }
  }],
  "notificationChannels": ["${CHANNEL}"],
  "alertStrategy": {"autoClose": "1800s"},
  "documentation": {"mimeType": "text/markdown",
    "content": "A bettor service answered with a 5xx error. Find the cause with the log queries in cfb-predictor/docs/monitoring.md (start with severity>=ERROR for the service named in this alert)."}
}
EOF
policy "Better Bettor: server errors" "$WORK/server_errors.json"

cat > "$WORK/uptime.json" <<EOF
{
  "displayName": "Better Bettor: app is down",
  "combiner": "OR",
  "conditions": [{
    "displayName": "/health failed from more than one region",
    "conditionThreshold": {
      "filter": "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.check_id=\"${CHECK_ID}\"",
      "aggregations": [{"alignmentPeriod": "1200s", "perSeriesAligner": "ALIGN_NEXT_OLDER",
                        "crossSeriesReducer": "REDUCE_COUNT_FALSE", "groupByFields": ["resource.label.host"]}],
      "comparison": "COMPARISON_GT", "thresholdValue": 1, "duration": "0s", "trigger": {"count": 1}
    }
  }],
  "notificationChannels": ["${CHANNEL}"],
  "alertStrategy": {"autoClose": "1800s"},
  "documentation": {"mimeType": "text/markdown",
    "content": "The public /health endpoint of bettor-orchestrator is failing. Check the service's revisions and logs in Cloud Run; roll back with the steps in cfb-predictor/docs/cloud_run_deployment.md."}
}
EOF
policy "Better Bettor: app is down" "$WORK/uptime.json"

cat > "$WORK/llm_calls.json" <<EOF
{
  "displayName": "Better Bettor: unusual LLM usage",
  "combiner": "OR",
  "conditions": [{
    "displayName": "More than 40 LLM analyses in an hour",
    "conditionThreshold": {
      "filter": "metric.type=\"logging.googleapis.com/user/bettor_llm_calls\" AND resource.type=\"cloud_run_revision\"",
      "aggregations": [{"alignmentPeriod": "3600s", "perSeriesAligner": "ALIGN_SUM", "crossSeriesReducer": "REDUCE_SUM"}],
      "comparison": "COMPARISON_GT", "thresholdValue": 40, "duration": "0s", "trigger": {"count": 1}
    }
  }],
  "notificationChannels": ["${CHANNEL}"],
  "alertStrategy": {"autoClose": "3600s"},
  "documentation": {"mimeType": "text/markdown",
    "content": "The public app made an unusual number of Anthropic calls, which cost money. If it isn't the team, change the access code (cfb-predictor/docs/cloud_run_deployment.md)."}
}
EOF
policy "Better Bettor: unusual LLM usage" "$WORK/llm_calls.json"

echo "Dashboard..."
if [ -n "$(gcloud monitoring dashboards list --project="$PROJECT_ID" --filter='displayName="Better Bettor"' --format='value(name)')" ]; then
  echo "  dashboard already exists (delete it in the console to recreate it from monitoring/dashboard.json)"
else
  gcloud monitoring dashboards create --project="$PROJECT_ID" --config-from-file=monitoring/dashboard.json > /dev/null
  echo "  created"
fi

echo "Done. Dashboard: https://console.cloud.google.com/monitoring/dashboards?project=${PROJECT_ID}"
echo "Alerts: https://console.cloud.google.com/monitoring/alerting?project=${PROJECT_ID}"
