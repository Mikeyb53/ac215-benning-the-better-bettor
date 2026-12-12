# Local kind subscriber testing against development Cloud SQL

This overlay replaces the fixture-backed subscriber routes in `bettor-local`
with real Google token verification and the development database
`ac215-l3d-labs:us-east1:l3d-labs-database-dev` / `bettor_db`. It does not
deploy to GCP, change IAM, or apply migrations. The OAuth client ID is read
from the existing `market-intel` Cloud Run service, but that service's
production database and processing resources are **not** used.

The local `mi-core` runs a limited accounts adapter using the normal subscriber
repository and Google verifier; it does not run the core processing API.
Gametime, Gameplan, and Gamehut use their normal service entrypoints. By default,
the gateway permits only GET/HEAD requests: signup, Gameplan previews **and**
saves are disabled because they write to the database. PlayerIntel's public
reader uses the development database and requires migration 011 and reader
grants. An empty database produces an empty listing. askMike requests are blocked
until its [separate RAG configuration](../kind-playerintel/README.md) is activated.
The ingestion CronJob remains
suspended. This is a local development configuration, not a
production security boundary: Kubernetes services remain accessible inside
the cluster, so do not run untrusted workloads there.

The local Kubernetes Secret `mi-dev-adc` contains the host's impersonated
Application Default Credentials, including refresh credentials. It is not
encrypted by this overlay. Anyone with sufficient cluster or Docker access can
read it; use only a trusted local cluster and delete the Secret when finished.
The development IAM identity must have the database permissions required by
the services.

## Setup

Use the isolated kubeconfig for the existing combined CFB + MI cluster. The
host ADC must impersonate
`market-intel-runtime-648@ac215-l3d-labs.iam.gserviceaccount.com`, and
`gcloud` must be authorized to describe the existing Cloud Run service.

```bash
# From market-intelligence/deploy/split
export KUBECONFIG="/path/to/bettor-kind.kubeconfig"
python3 kind-dev/create_secrets.py
kubectl kustomize kind-dev --load-restrictor LoadRestrictionsNone \
  | kubectl --context kind-bettor-local apply -f -
for service in mi-gateway mi-core mi-gametime mi-gameplan mi-gamehut mi-playerintel; do
  kubectl --context kind-bettor-local -n mi-development \
    rollout status "deployment/$service" --timeout=180s
done
```

The Google client must permit the exact frontend origin
`http://localhost:3000`; `http://127.0.0.1:3000` is a different origin. If
the OAuth consent screen is in testing mode, the account must also be an
allowed test user. Existing accounts must have an active invitation.

## Enable development Gameplan writes

Only with approval to create records in the clone, apply the separate opt-in
overlay:

```bash
kubectl kustomize kind-dev-write --load-restrictor LoadRestrictionsNone \
  | kubectl --context kind-bettor-local apply -f -
kubectl --context kind-bettor-local -n mi-development \
  rollout status deployment/mi-gateway --timeout=180s
```

Only authenticated subscriber `POST .../gameplan/preview` and `POST
.../gameplan/plans` are enabled; signup and other write routes remain blocked.
Previews create records as well as saved plans. Reapply `kind-dev` to return
to the default read-only policy.

To check the local adapter and gateway:

```bash
cd kind-dev
MI_KIND_DEV_URL=http://127.0.0.1:18080 \
  ../../../.venv/bin/python -m unittest -v test_accounts test_gateway
```

For the opt-in write overlay, also set `MI_KIND_DEV_WRITES=1`; the tests check
that unauthenticated writes are rejected and do not create records.

## Stop using development credentials

To restore the synthetic fixture deployment before removing credentials:

```bash
kubectl kustomize kind-smoke --load-restrictor LoadRestrictionsNone \
  | kubectl --context kind-bettor-local apply -f -
kubectl --context kind-bettor-local -n mi-development delete secret \
  mi-dev-adc mi-dev-database-auth
```

Alternatively, deleting `bettor-local` removes its local Kubernetes Secrets
and volumes. Do not delete the Cloud SQL database.
