# CFB Predictor + Market Intelligence on local kind

For isolated, fixture-only Pulumi stacks that run alongside an existing kind deployment,
see the [Pulumi kind guide](../kind-pulumi/README.md).

Runs CFB Predictor (namespace `bettor`) and the Market Intelligence fixture overlay
(namespace `mi-development`) in one local kind cluster, `bettor-local`. It mirrors the
Service names and ports in [`../gke/bettor_stack.py`](../gke/bettor_stack.py), with local
`:kind` images, local-path PVCs instead of GCS FUSE, one replica each and smaller resources.

| URL | Service |
|-----|---------|
| `http://127.0.0.1:3000` | CFB web (NodePort 30300) → `orchestrator:8000` |
| `http://127.0.0.1:18080` | MI gateway (NodePort 30080) |

The orchestrator's `PLAYERINTEL_API_URL` and `SUBSCRIBER_API_URL` point to
`mi-gateway.mi-development.svc.cluster.local:8080`, so PlayerIntel, Gametime/Gameplan/Gamehut
subscriber tools and askDilzafer go through the cluster DNS. The default **MI fixture mode** uses synthetic
tokens (`subscriber`, `staff`, `unapproved`), no SQL, OAuth, live RAG or models. CFB uses the
real `CFBD_API_KEY` and `ANTHROPIC_API_KEY` from `cfb-predictor/.env`, so user-triggered
analysis or data refreshes call those paid APIs.

For real Google subscriber login and read-only development Cloud SQL access,
see the separate [kind development overlay](../../../market-intelligence/deploy/split/kind-dev/README.md).
That overlay disables writes by default and offers a separate opt-in for
development Gameplan preview and save. PlayerIntel reads the development
database, while askDilzafer requires the separate
[PlayerIntel AI overlay](../../../market-intelligence/deploy/split/kind-playerintel/README.md);
the fixture smoke checks below apply only when the fixture overlay is active.

Ports 3000 and 18080 must be free (stop the Compose web container first if it is running).

## Deploy

Run from `cfb-predictor/`, with Docker, `kind` and `kubectl` installed:

```bash
export KUBECONFIG="$HOME/.kube/bettor-local-kind"   # do not touch other clusters' contexts
kind create cluster --name bettor-local --config deployment/kind/cluster.yaml \
  --kubeconfig "$KUBECONFIG" --wait 180s

for s in etl_worker:etl regression_service:regression vector_db:vector-db orchestrator:orchestrator; do
  docker build -t "bettor-${s#*:}:kind" "src/${s%%:*}"
done
docker build -t bettor-web:kind frontend
docker build -t mi-split-api:local ../market-intelligence

# Import only the native platform (kind load can fail on multi-platform indexes).
set -o pipefail
docker image save bettor-etl:kind bettor-regression:kind bettor-vector-db:kind \
    bettor-orchestrator:kind bettor-web:kind mi-split-api:local \
    nginxinc/nginx-unprivileged:1.28-alpine \
  | docker exec -i bettor-local-control-plane ctr --namespace=k8s.io \
      images import --platform linux/arm64 --snapshotter=overlayfs -

kubectl kustomize ../market-intelligence/deploy/split/kind-smoke \
    --load-restrictor LoadRestrictionsNone | kubectl apply -f -

# Resolve secrets the same way as Compose, without printing their values.
kubectl create namespace bettor
python3 deployment/kind/create_secrets.py

kubectl apply -k deployment/kind
kubectl -n bettor rollout status deploy/etl-worker --timeout=300s
```

Use `--platform linux/amd64` on Intel.
Compose resolves `.env` quotes and gives variables in the shell precedence over `.env`;
the secrets script uses those resolved values. Do not use `kubectl --from-env-file`
directly on quoted Compose values: it retains their quote characters. After updating
either secret on an existing cluster, restart the ETL worker and orchestrator:

```bash
kubectl --context kind-bettor-local -n bettor rollout restart deploy/etl-worker deploy/orchestrator
```

## Seed data

The ETL writes `complete_df.csv` to the `cfb-data` PVC. To reuse data from a Compose stack
instead of a paid refresh, copy it in, then restart the readers:

```bash
tmp=$(mktemp -d); docker cp cfb-predictor-etl-worker-1:/app/data/. "$tmp/"
pod=$(kubectl -n bettor get pod -l app=etl-worker -o name | cut -d/ -f2)
for f in "$tmp"/*; do kubectl -n bettor cp "$f" "$pod:/app/data/$(basename "$f")"; done
rm -rf "$tmp"
kubectl -n bettor rollout restart deploy/regression-service deploy/orchestrator
```

## Check

```bash
curl -fsS http://127.0.0.1:3000/api/health
curl -fsS http://127.0.0.1:3000/api/playerintel/injuries        # orchestrator → MI gateway
curl -fsS -H 'Authorization: Bearer subscriber' -H 'Content-Type: application/json' \
  -d '{"game_id":"fixture-game","question":"Player news?","history":[]}' \
  http://127.0.0.1:3000/api/subscriber/askmike
python3 ../market-intelligence/scripts/smoke_services.py --url http://127.0.0.1:18080
```

Local validation (kind 0.33.0, Kubernetes 1.36.4, ARM64): 5 CFB and 6 MI workloads ready
with no restarts, 25 MI smoke checks passed, and the CFB → MI path returned injuries and
cited askDilzafer answers. Anonymous askDilzafer requests got 401 and unapproved ones 403, and
seeded PVC data survived an ETL pod replacement. The six-hour ingestion CronJob stays
suspended.

## Remove

```bash
kind delete cluster --name bettor-local
```
