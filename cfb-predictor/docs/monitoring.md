# Production monitoring

The Cloud Run app is monitored with Cloud Logging and Cloud Monitoring. Everything below is set
up by `scripts/setup_monitoring.sh` (run once after the first deploy; safe to rerun).

| Layer | What | Where |
|---|---|---|
| Logs | Every request (status, latency) and every app log line, from all three services | Cloud Logging |
| Structured events | Named app events with their numbers (below) | Cloud Logging, `jsonPayload` |
| Metrics | Cloud Run's built-in metrics, plus five log-based metrics | Cloud Monitoring |
| Alerts | Server errors, app down, unusual LLM usage, sent by email | Cloud Monitoring > Alerting |
| Uptime | `/health` on the public URL, every 15 minutes from several regions | Cloud Monitoring > Uptime checks |
| Dashboard | "Better Bettor", 8 charts and a log panel | Cloud Monitoring > Dashboards |

## Structured logs

On Cloud Run, `LOG_FORMAT=json` makes each service write one JSON object per line
(`cloud_logging.py` in each service). Cloud Logging reads `severity` as the entry's level and keeps
the other fields as searchable `jsonPayload` fields. Tracebacks stay in the message, where Error
Reporting picks them up. Locally (docker compose) logs stay plain text.

| `jsonPayload.event` | Service | Fields | Meaning |
|---|---|---|---|
| `week_predicted` | orchestrator | `season`, `week`, `games`, `skipped`, `opportunities` | The weekly board was built |
| `llm_call` | orchestrator | `model`, `seconds`, `input_tokens`, `output_tokens` | One LLM analysis (costs money) |
| `plan_locked` | orchestrator | `season`, `week`, `bets`, `total_staked` | A weekly plan was saved |
| `week_graded` | orchestrator | `season`, `week`, `complete` | A locked week was graded |
| `upstream_error` | orchestrator | `url` | A call to the ETL or regression service failed (the user sees a 502) |
| `batch_predicted` | regression | `season`, `games`, `skipped`, `seconds` | Predictions for a week's games |
| `scrape_completed` | etl | `season`, `rows`, `data_version` | CFBD stats were refreshed |
| `scrape_failed`, `slate_failed` | etl | `season` (and `week`) | A CFBD scrape or slate failed after retries |
| `cfbd_retry` | etl | `url`, `attempt`, `problem` | A CFBD request failed and is being retried |

## Log-based metrics

| Metric | Counts |
|---|---|
| `bettor_server_errors` | 5xx responses from any bettor service (from Cloud Run's request logs) |
| `bettor_cfbd_retries` | `cfbd_retry` events |
| `bettor_data_failures` | `scrape_failed` and `slate_failed` events |
| `bettor_llm_calls` | `llm_call` events |
| `bettor_plans_locked` | `plan_locked` events |

## Alerts

| Policy | Fires when | First step |
|---|---|---|
| Better Bettor: server errors | Any 5xx response in 5 minutes | The log query "Errors" below, for the service named in the alert |
| Better Bettor: app is down | `/health` fails from more than one region | Cloud Run > bettor-orchestrator > Revisions and Logs; roll back if a deploy broke it |
| Better Bettor: unusual LLM usage | More than 40 LLM analyses in an hour | If it isn't the team, change the access code |

Alerts go to the email given when the setup script first ran, and close themselves once the problem stops.

## Log queries for investigating

Paste these into Logs Explorer (Cloud Logging > Logs Explorer), or run them with
`gcloud logging read '<query>' --project=bettor-project --freshness=1d`.

```
# Errors from any service
resource.type="cloud_run_revision" resource.labels.service_name:"bettor-" severity>=ERROR

# Why did a request return 502? The orchestrator's view, then the ETL's
jsonPayload.event="upstream_error"
resource.labels.service_name="bettor-etl" severity>=WARNING

# Is CFBD slow today?
jsonPayload.event="cfbd_retry"

# What did the LLM cost this week? (tokens per call)
jsonPayload.event="llm_call"

# Slow requests
resource.type="cloud_run_revision" resource.labels.service_name:"bettor-" httpRequest.latency>"10s"
```

This is how the first Cloud Run problems were found: the ETL's logs showed
`Read timed out. (read timeout=15)` from CFBD, which led to the retry fix in `src/etl_worker/cfbd.py`.
Those retries now show up as `cfbd_retry` events and on the dashboard.

## Setup

```bash
bash scripts/setup_monitoring.sh      # from cfb-predictor/, as yourself; asks for the alert email once
```

The uptime check calls `/health` about 12 times an hour, each a fast request, so its cost is
negligible. The orchestrator still scales to zero between checks.
