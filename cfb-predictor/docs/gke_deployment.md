# Deploying to Kubernetes (GKE)

Milestone 5 runs The Better Bettor on **GKE Autopilot**, deployed with **Pulumi** (Python). The
Cloud Run deployment ([cloud_run_deployment.md](cloud_run_deployment.md)) keeps working alongside
it; both use the same images, buckets, secrets and Google service accounts.

## What runs in the cluster

```mermaid
flowchart LR
    U(("Browser")) -->|"http, load balancer"| WEB["web<br/>nginx + React<br/>1–3 pods"]
    WEB -->|"/api/*"| OR["orchestrator<br/>1–5 pods"]
    OR --> ETL["etl-worker<br/>1 pod"]
    OR --> REG["regression-service<br/>1–3 pods"]
    OR --> VDB[("vector-db<br/>Qdrant + 10 GiB disk")]
    OR --> LLM["Anthropic API"]
    ETL --> CFBD["College Football Data"]
    ETL & REG & OR -.-> GCS[("Cloud Storage<br/>stats, model, plans")]
```

| Kubernetes object | What it's for |
|---|---|
| Autopilot cluster `bettor-cluster` (us-central1) | Google manages the nodes; you pay for the pods' requests |
| Namespace `bettor` | Everything below |
| StatefulSet + Service `vector-db` | Qdrant as its own service with a persistent disk. On Cloud Run the vector store lived inside the orchestrator, which limited it to one instance; here the orchestrator is stateless and can scale out |
| Deployments + Services `orchestrator`, `etl-worker`, `regression-service`, `web` | The four app containers. The names match Docker Compose, so the apps' default URLs work unchanged |
| HorizontalPodAutoscalers | `orchestrator` 1–5, `regression-service` 1–3, `web` 1–3 pods, adding a pod when average CPU passes 60% of the request. The ETL stays at one pod because it writes the shared stats file |
| Service `web` of type LoadBalancer | The only public address. nginx forwards `/api/*` to the orchestrator inside the cluster, so the API, ETL, model and Qdrant can't be reached from outside |
| Kubernetes service accounts + Workload Identity | Each pod acts as the Google service account its Cloud Run service uses, with the same bucket roles; no key files |
| Secrets `orchestrator-secrets`, `etl-secrets` | Copied from Secret Manager at deploy time; encrypted with Cloud KMS in Pulumi's state |
| Cloud Storage FUSE volumes | The stats bucket at `/app/data` and the ML bucket's `production/` folder at `/app/production`, as on Cloud Run |

The program is [deployment/gke/bettor_stack.py](../deployment/gke/bettor_stack.py). Its tests run it
against Pulumi's mocks (no cloud calls) and run in CI with the other suites.

## Tools

Everything runs in a **deployment container** ([deployment/Dockerfile](../deployment/Dockerfile)) with
gcloud, kubectl, the GKE auth plugin, Pulumi and uv, so nothing needs installing besides Docker and
gcloud. The scripts mount the repository and a copy of your gcloud login into it.

| Script (run from `cfb-predictor/`) | What it does |
|---|---|
| `scripts/setup_gke.sh` | Once: enables the GKE and Cloud KMS APIs, creates the `bettor-project-pulumi` bucket for Pulumi's state and a KMS key for its secrets, and creates the Pulumi stack `dev` |
| `scripts/deploy_gke.sh` | Builds and pushes the four images tagged with the commit, then `pulumi up`. The first run creates the cluster (about 10 minutes) |
| `scripts/deploy_gke.sh destroy` | Deletes the cluster and everything in it, which stops the billing. The buckets, secrets and images stay |
| `scripts/gke_shell.sh` | A shell in the deployment container with kubectl pointed at the cluster |

## First deployment

Prerequisites: `scripts/setup_cloud_run.sh` has run (service accounts, buckets, secrets), Docker
is running, and you're signed in to gcloud as a project owner.

```bash
gcloud auth application-default login       # once: credentials Pulumi uses inside the container
bash scripts/setup_gke.sh
git add deployment/gke/Pulumi.dev.yaml && git commit -m "Add the GKE Pulumi stack settings"
bash scripts/deploy_gke.sh
```

The script ends by printing the app's address, `http://<ip>/`. The new Qdrant starts empty, so open
the app, enter the access code and click **Refresh data** on This Week once.

## Scaling demo

1. In one terminal, watch the autoscalers and pods:
   ```bash
   bash scripts/gke_shell.sh
   kubectl get hpa,pods --watch
   ```
2. In another, start the load test ([loadtest/locustfile.py](../loadtest/locustfile.py)). It calls
   **Suggest stakes** (`/api/allocate`), a 5,000-week Monte Carlo in the orchestrator, so it uses real
   CPU but needs no access code and makes no LLM calls:
   ```bash
   docker run --rm -p 8089:8089 -v "$(pwd -W 2>/dev/null || pwd)/loadtest:/mnt/locust" \
     locustio/locust:2.47.0 -f /mnt/locust/locustfile.py -H http://<ip>
   ```
   Open http://localhost:8089 and start 100 users at 5 per second.
3. Within a minute or two the orchestrator's CPU passes 60% and the HPA adds pods (Autopilot adds
   capacity for them as needed). Stop the test and the extra pods go away about a minute later.

## Costs

Autopilot bills for the pods' CPU and memory requests (about 4 vCPU and 7 GiB at rest, counting the
storage sidecars: roughly $5–6 a day) plus the load balancer. The cluster management fee is covered by GKE's free tier for one
cluster. Run `bash scripts/deploy_gke.sh destroy` between demos; a redeploy takes about 10 minutes.
