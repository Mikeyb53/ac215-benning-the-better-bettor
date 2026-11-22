# Deploying to Cloud Run

The app runs serverless on Cloud Run: four services that scale to zero, so the VM can stay off.
`docker compose` remains the way to run it locally.

| Service | Access | Role | Reads / writes |
|---|---|---|---|
| `bettor-web` | **Public URL**: the app people open | The React app in nginx; forwards `/api/*` to the orchestrator | Nothing |
| `bettor-orchestrator` | **Public URL**; costly actions need the access code | API, the original one-page UI, embedded vector store | Season stats (read), `production/calibration.json`, plans bucket |
| `bettor-etl` | Private | CFBD scraping, odds | Season stats (write) |
| `bettor-regression` | Private | Score predictions | Season stats (read), `production/model.joblib` |

How it differs from Docker Compose:

- **Shared data:** the `cfb_data` volume becomes bucket `gs://bettor-project-app-data`, mounted at
  `/app/data` in all three services, so the code's paths don't change.
- **Vector store:** there's no Qdrant server. With `QDRANT_URL` empty, Qdrant runs in memory inside
  the orchestrator, and a snapshot in the plans bucket (`vector-store/snapshot.json`) restores it
  at startup. The vector store is in one process, so the orchestrator runs as a single instance.
- **Model and calibration:** the app serves what the Vertex AI Pipeline promoted to
  `gs://bettor-project-ml/production/`, mounted read-only. New promotions reach the app on the next
  cold start or redeploy.
- **Paper mode:** the promoted home-field and margin values are used, but the model weight stays
  at 0.5. A calibrated weight of 0 means the backtest found no edge, so the UI labels picks as
  paper picks rather than turning them off.
- **Service sign-in:** the orchestrator sends a Google ID token to the private services
  (`SERVICE_AUTH=true`); each private service allows only the orchestrator's service account.
- **Secrets:** API keys and the access code come from Secret Manager, not `.env`.
- **The web app:** as in Compose, nginx serves the app and forwards `/api/*` to the orchestrator,
  here to its public `https://…run.app` URL (`API_UPSTREAM`, set by the deploy script). The browser
  sees one origin, so no CORS setup is needed, and the page asks for the access code the first time
  a guarded action needs it.

## First deploy

Run from `cfb-predictor/` on a machine with Docker and `gcloud`, signed in as yourself
(`gcloud auth login`). The Vertex AI setup and at least one promoted pipeline run must come first.

```bash
bash scripts/setup_cloud_run.sh       # one-time and safe to rerun; asks for the Anthropic key and access code
bash scripts/deploy_cloud_run.sh      # builds, pushes and deploys all four services
```

The script finishes by checking `/health` and `/status`, checking that the web app reaches the API,
and printing both URLs. The stats bucket starts empty, so open the web app's URL, click
**Refresh data** and enter the access code. That first scrape takes several minutes, and also
fills the coach's vector store for every team.

## Redeploying

```bash
bash scripts/deploy_cloud_run.sh                       # all four services
bash scripts/deploy_cloud_run.sh bettor-web            # one service
```

Commit first: images are tagged with the git commit, and the script warns about uncommitted changes.

## Rolling back

Every deploy creates a revision. List them, then send all traffic to an earlier one:

```bash
gcloud run revisions list --service=bettor-orchestrator --region=us-central1 --project=bettor-project
gcloud run services update-traffic bettor-orchestrator --to-revisions=REVISION_NAME=100 --region=us-central1 --project=bettor-project
```

## Changing the access code

```bash
printf 'NEW_CODE' | gcloud secrets versions add app-access-code --data-file=- --project=bettor-project
bash scripts/deploy_cloud_run.sh bettor-orchestrator
```

## Turning on team news (Exa)

The matchup analysis can add recent injury, suspension and weather news from [Exa](https://exa.ai).
It's off until an `exa-api-key` secret exists; the deploy script passes it to the orchestrator when it does.

```bash
printf 'EXA_KEY' | gcloud secrets create exa-api-key --data-file=- --project=bettor-project
gcloud secrets add-iam-policy-binding exa-api-key --project=bettor-project \
  --member=serviceAccount:bettor-orchestrator@bettor-project.iam.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor
bash scripts/deploy_cloud_run.sh bettor-orchestrator
```

`setup_cloud_run.sh` also offers to store the key (press Enter to skip).

## Logs

Each service's logs are under Cloud Run > the service > Logs, and in Cloud Logging.
