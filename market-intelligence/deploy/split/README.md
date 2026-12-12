# Local split-service development

This is a local-first split of the existing Market Intelligence API, not a
production migration. Gametime, Gameplan, Gamehut, and public Playerintel run
alongside the existing MI core service. One gateway preserves existing API paths and authorization
headers, so the subscriber frontend and orchestrator do not need new contracts.
All components initially share the same application image and Python libraries
but run in separate processes/containers with independent resource limits.
Their source lives in [service-owned packages](../../src/market_intelligence/services).
Compose and Kubernetes explicitly select
`market_intelligence.services.<service>.main:app`; they do not depend on
`MI_SERVICE` to choose their workload. The environment selector is retained for
the existing default entrypoint and test fixtures.

## Service boundaries

| `MI_SERVICE` | Owned routes |
| --- | --- |
| `gametime` | Staff `/api/v1/gameday/*` and subscriber `/api/v1/subscribers/gameday/*` |
| `gameplan` | `POST .../gameplan/preview` and `POST .../gameplan/plans`, staff and subscriber |
| `gamehut` | `GET .../gameplan/plans`, plan detail, and plan results, staff and subscriber |
| `core` | Signup/account endpoints, reports, signals, questions, source evaluation, pipeline monitoring, betting agent, replay APIs, and background tasks |
| `playerintel` | Public injuries API, legacy React redirect, and subscriber-only `POST /api/v1/subscribers/askmike`; no ingestion HTTP endpoint |
| `monolith` | All original routes; remains the default when `MI_SERVICE` is unset |

Playerintel is opt-in and is not added to the default monolith. Its feed ingestion
runs in a separate short-lived job, not in public HTTP requests. See
[Playerintel setup and policy](PLAYERINTEL.md).

Gamehut is the saved-plan/history/results experience, not the analyst replay
worker or betting agent. Those remain in core. Gameplan and Gamehut share the
existing database tables; a saved plan is not transferred by a new HTTP call.
The gateway dispatches GET plan routes to Gamehut and POST preview/save routes
to Gameplan. Query strings, request bodies, status codes, and OAuth bearer
headers are passed through; business requests are not retried by the gateway.

Interactive services do not initialize Gemini, RAG, Cloud Storage, or Cloud Tasks
clients at startup. They still verify Google tokens and check subscriber
approval in the database on each protected subscriber request. Existing staff
allowlisting, subscriber ownership namespaces, and `Cache-Control: no-store`
are preserved. Each response identifies its application profile in
`X-MI-Service`.

Every application provides:

- `/health`: process liveness, independent of the database.
- `/ready`: read-only `SELECT 1` database connectivity check. Gametime and core
  also check the separate Gameday database identity when configured. This is
  not a migration, schema/grant audit, or full business-readiness check.
- `/api/v1/config`: the public OAuth client ID.
- Its own `/docs` and `/openapi.json`; through the gateway those documentation
  URLs describe core only. Access a service directly for its own schema.

Playerintel public reads require database settings but not OAuth. Optional askDilzafer
requires subscriber authentication and separate RAG/model configuration. Its readiness also verifies
that the two migration-011 tables can be read. Its API is intentionally public;
other services' authorization requirements are unchanged.

## Local container smoke test (no cloud access)

From this directory, with Docker Desktop running and Compose 2.24.4 or newer:

```bash
docker compose -p mi-split-validation -f compose.yaml -f compose.smoke.yaml \
  up --build --wait --wait-timeout 240
python3 ../../scripts/smoke_services.py
docker compose -p mi-split-validation -f compose.yaml -f compose.smoke.yaml down
```

Only the gateway is published, at `http://127.0.0.1:18080`. Change
`MI_GATEWAY_PORT` and pass the same URL with `--url` to the smoke script if
that port is occupied. `down` only removes this Compose project's resources;
do not prune unrelated Docker data.

The override mounts a **test-only app factory** from
[service_fixture.py](../../tests/service_fixture.py). It uses the real routing,
startup profiles, request validation, and authorization dependencies, with
injected fake token verification, repositories, and core clients. It has no
ADC mount and does not connect to Cloud SQL, Gemini, or Cloud Tasks.
Fixture tokens are not accepted by the normal application. Test fixtures are
not copied into the runtime image. The smoke script checks real HTTP dispatch
to all five API containers, including 401/403/422 paths.

The current smoke stack runs five API containers plus the gateway and checks 25
HTTP cases. Playerintel uses synthetic injury records, never live patient or
subscriber data.
These are not live SQL, real Google sign-in, model-quality, or load tests.
The automated Python tests additionally exercise preview/save/read/results
across separate app instances with a shared fake repository, ownership,
revoked subscriber access, database failures, startup isolation, and exact
route/OpenAPI-operation parity with the monolith.
The existing opt-in PostgreSQL suite also verifies a real preview/save/read/
results flow through separate service apps and separate repository instances,
using a disposable database with fake OAuth and account approval.

## Local kind Kubernetes smoke deployment (no cloud access)

The [kind smoke overlay](kind-smoke/kustomization.yaml) runs the same five APIs
and gateway using the Compose test fixture. It is **test-only**: synthetic
subscriber tokens, repositories and askDilzafer answers, no credentials or Secrets.
Never use this overlay on a shared or cloud cluster. API readiness probes use
`/health` here because the fixture has no database; normal manifests retain
their real `/ready` SQL checks. This validates Kubernetes startup, DNS, Service
routing and HTTP contracts, not SQL, real OAuth, live RAG or model quality.

With Docker, `kind` and `kubectl` installed, run from this directory:

```bash
# Separate kubeconfig: do not change another cluster's current context.
export KUBECONFIG="$HOME/.kube/mi-local-kind"
kind create cluster --name mi-local --config kind-smoke/cluster.yaml \
  --kubeconfig "$KUBECONFIG" --wait 180s
docker build -t mi-split-api:local ../..
kind load docker-image mi-split-api:local \
  nginxinc/nginx-unprivileged:1.28-alpine --name mi-local
kubectl kustomize kind-smoke --load-restrictor LoadRestrictionsNone \
  | kubectl --context kind-mi-local apply -f -
kubectl --context kind-mi-local -n mi-development wait \
  --for=condition=Available deployment --all --timeout=240s
curl --fail http://127.0.0.1:18080/health
python3 ../../scripts/smoke_services.py --url http://127.0.0.1:18080
```

Pull `nginxinc/nginx-unprivileged:1.28-alpine` first if absent locally.
`LoadRestrictionsNone` is required only to read this trusted repository's
shared fixture and manifests outside the overlay directory. Port 18080 must
be free. It is bound to loopback only; no long-running port-forward is needed.
After a gateway rollout, allow NodePort endpoints to converge before testing.

Docker Desktop may cache only native-platform layers in a multi-platform
image index. If `kind load` fails with `content digest ... not found`, import
only the native platform (use `linux/amd64` on Intel instead):

```bash
set -o pipefail
docker image save mi-split-api:local nginxinc/nginx-unprivileged:1.28-alpine \
  | docker exec -i mi-local-control-plane ctr --namespace=k8s.io \
      images import --platform linux/arm64 --snapshotter=overlayfs -
```

The local ARM64 test used kind 0.33.0 and Kubernetes 1.36.4: six deployments
became available and all **25 HTTP smoke checks passed**. It exposed and fixed
nginx FastCGI/uWSGI/SCGI temporary paths that were incompatible with the
read-only root filesystem. The six-hour UTC ingestion CronJob remains suspended.
This overlay does not include the CFB frontend or orchestrator; to run it in
one cluster with CFB Predictor, see
[`cfb-predictor/deployment/kind/README.md`](../../../cfb-predictor/deployment/kind/README.md).

The cluster stays running for inspection. To remove **only this cluster**:

```bash
kind delete cluster --name mi-local
```

## Connect to the cloned development Cloud SQL database

The development instance is
`ac215-l3d-labs:us-east1:l3d-labs-database-dev`, with database `bettor_db`
and IAM database user `market-intel-runtime-648@ac215-l3d-labs.iam`.
`l3d-labs-database-dev` is the instance name, not a database name.
Read-only checks against this clone succeeded on December 10, 2026.
Never substitute the production instance.

1. Copy `.env.example` to `.env` here. Both `.env` and credential JSON files are
   ignored. Fill in the cloned instance's `project:region:instance`,
   `OAUTH_CLIENT_ID`, and staff allowlist. Core also requires the processing and
   task settings shown in the template. Use development-only queues, buckets,
   RAG resources, and task targets. No scheduler is started by Compose.
2. Use local Application Default Credentials. ADC must represent or impersonate
   the identity configured in `DATABASE_USER`; logging in as an unrelated user
   is insufficient for that IAM database username. Impersonation requires
   permission to mint tokens for the service account. The runtime identity
   needs Cloud SQL connection and IAM-login permissions, an existing PostgreSQL
   IAM user, and the required database grants. No IAM changes are made here.
3. If ADC is not at
   `~/.config/gcloud/application_default_credentials.json`, set `ADC_FILE` to
   its absolute path. Compose mounts that file read-only. Confirm the clone's
   network path is reachable from Docker. The Python Connector authenticates
   connections; it does not create access to a private network.
4. Start the normal stack, **without the smoke override**:

   ```bash
   docker compose up --build --wait --wait-timeout 240
   docker compose exec gametime python -c \
     "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/ready', timeout=20).status)"
   docker compose exec gameplan python -c \
     "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/ready', timeout=20).status)"
   docker compose exec gamehut python -c \
     "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/ready', timeout=20).status)"
   ```

   Compose health checks use liveness, not database readiness; `up --wait` alone
   does not verify database access. Inspect core readiness separately as well.
5. To connect an existing local CFB orchestrator, set `SUBSCRIBER_API_URL` to
   the gateway URL reachable from that process and disable Cloud Run
   service-token injection locally (`SUBSCRIBER_SERVICE_AUTH=false`). For a
   container on Docker Desktop, the host URL is normally
   `http://host.docker.internal:18080`; for a host process, use
   `http://127.0.0.1:18080`. Subscriber Google-token verification remains on.
   Ensure the OAuth client allows the local frontend origin.
6. With an approved development subscriber, verify upcoming games and quote
   history, preview and save a paper plan, then read the same plan/results in
   Gamehut. Also verify denial for another subscriber and a revoked account.
   Saves create records in the clone; obtain approval before write tests and
   track any test records for cleanup. Do not apply migrations automatically.
7. Stop the stack with `docker compose down` after testing.

Core startup creates its normal clients but does not automatically run replay
or process reports. Report submission may enqueue work; do not test it against
production resources or assume managed Cloud Tasks can reach localhost.

## Kubernetes manifests (render only for now)

```bash
kubectl kustomize . > /tmp/mi-split-development.yaml
```

This renders five API Deployments and ClusterIP Services, separate Kubernetes
service accounts, and an internal gateway in namespace `mi-development`.
It also renders a **suspended** Playerintel CronJob for `0 */6 * * *` in UTC.
It does not create a cluster, change Pulumi, apply resources, configure IAM, or
modify CI/CD. It is not a production-ready GKE deployment.

Before any later cluster deployment:

- Load/publish the built API image and replace `mi-split-api:local` with the
  intended immutable image reference. Pin the gateway image by digest.
- Provide Secret `mi-database-auth` with the database, OAuth, and staff settings;
  provide core-only processing settings in `mi-core-config`. Do not commit
  generated Secret manifests or credential files.
- Provide separate Playerintel reader/job configuration and apply its manual
  migration/grants as described in [Playerintel setup](PLAYERINTEL.md). Normal
  Compose startup includes the reader, but never the opt-in ingestion job.
- Configure and verify Workload Identity Federation for GKE and appropriate
  Google/database grants for each Kubernetes service account. An ADC file
  mounted by Compose is not present in the Kubernetes manifests. A non-GKE
  local cluster would need an explicitly configured development ADC mount.
- Confirm clone schema/grants and private-network reachability.
- Decide ingress/TLS and network policy. All provided Services are internal;
  no public LoadBalancer or Ingress is created. Do not expose task endpoints
  without the existing token checks.
- Verify startup, readiness, shutdown, and authenticated flows on the cluster.
  Point existing task/scheduler callers only at core and retain their OIDC
  audiences. No caller target is changed by this patch.

The initial values are one replica per workload, one CPU/1 GiB limit per API
container, and a Uvicorn concurrency ceiling of eight. These are conservative
development starting points, **not benchmark-derived optimal settings**.
The provided liveness probes do not depend on database health; readiness does.
The gateway health endpoint checks only its own process, not all upstreams.

## Performance and remaining validation

Independent containers permit independent resource tuning and later scaling;
the change does not prove a latency or throughput improvement. Existing SQL,
forecast fitting, and connection-per-operation behavior are unchanged. The
Python Connector remains the connection path for Cloud SQL; no redundant Auth
Proxy or connection pool was added.

Before raising replicas or concurrency, measure the shared database connection
budget, including core, odds ingestion, readiness probes, rollout overlap, and
administrative reserve. Consider bounded pooling separately. Compare the
monolith and split deployment with the same data and interactive/background
load: per-route p50/p95/p99, errors, throughput, queue age, CPU/memory, database
connections/waits, and cost. Investigate the replay errors recorded in the
[performance review](../../PERFORMANCE_SCALING_REVIEW.md).

Source-layout follow-up validation:

- The full disposable-PostgreSQL regression suite, including both database
  drivers and cross-service saved plans, passed **354 tests and 7 subtests**
  with no skips and **79.32% line coverage**, above the existing 70% gate.
- The rebuilt, non-editable installed image preserved exact OpenAPI content
  for all six profiles compared with the pre-refactor image. Each service
  entrypoint, both service-owned HTML assets, and the relocated ingestion and
  training CLI help commands were checked inside the installed image.
- Five healthy API containers plus the gateway passed all **22 HTTP smoke
  checks** with fixture auth/database/cloud dependencies. Both packaged HTML
  pages were served successfully. Test containers were removed afterward.
- Kustomize rendered **22 objects**, including five API Deployments with
  explicit service-owned entrypoints, a gateway Deployment, and the suspended
  six-hour UTC ingestion CronJob. This is not cluster execution.
- No cloud deployment, migration, live model ingestion, or performance/load
  testing was performed for this source-layout refactor.

Earlier split-service validation on December 10, 2026:

- The full Python suite, including the existing CI PostgreSQL tests and the
  new split-service SQL flow, passed **322 tests and 7 subtests, with no
  skips**. Total line coverage was **78.55%**, exceeding the existing 70%
  gate. PostgreSQL 16 ran in a task-specific disposable container; no cloud
  database was accessed. The initial no-database run passed with the opt-in
  PostgreSQL tests skipped, as expected.
- All Python files passed Ruff 0.12.0. Kubernetes manifests rendered with
  `kubectl kustomize` (17 objects, including five Deployments). This is
  render validation, not cluster admission or execution.
- The Compose API image built successfully. Four healthy API containers
  and the gateway passed **19 real HTTP smoke checks** using the test-only
  repository/auth/cloud fixtures.
- With Gameplan stopped, Gametime, Gamehut, and core continued returning
  HTTP 200 on the checked authenticated fixture routes. Requests to Gameplan
  failed explicitly with HTTP 504. After Gameplan restarted, all 19 smoke
  checks passed again. This demonstrates basic failure isolation, not
  throughput or shared-database failure isolation.
- An initial Docker disk-space failure was resolved before the successful
  container tests. No unrelated Docker resources or cache were deleted.
- Follow-up Cloud SQL checks succeeded using local ADC impersonating the
  runtime service account and the normal application Python Connector.
  The clone was RUNNABLE with IAM database authentication enabled.
  Ten checked subscriber, contest, quote, plan, and injury-related relations
  were present with SELECT access. The score lookup and source-lock functions
  were present with EXECUTE access. INSERT privileges for previews, plans, and
  subscriber accounts were checked without executing writes.
- Gametime, Gameplan, and Gamehut each returned HTTP 200 from `/ready`
  against the clone, and each denied an unauthenticated business request with
  HTTP 401. These checks used in-process TestClient apps on the host, not
  Docker or Kubernetes, with a placeholder OAuth client ID for readiness only.
  A bounded Gameday repository query returned one upcoming game. These are
  connectivity/smoke results, not performance benchmarks or complete schema
  and permission audits.
- Real Google sign-in, Docker-to-Cloud-SQL connectivity, development database
  writes, load testing, cluster execution, and production rollout remain
  unverified. No migrations, application data writes, IAM changes, or hosted
  CI runs were performed during the clone verification.
