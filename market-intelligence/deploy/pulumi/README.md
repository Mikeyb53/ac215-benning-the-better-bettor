# Market Intelligence Pulumi workload stack

This separate Pulumi project renders the checked-in `../split/kubernetes` manifests and
gateway configuration for an existing GKE cluster. Local kind deployments continue
to use Kustomize and its overlays. The stack does not create a cluster or namespace,
provision cloud services, configure IAM, apply database migrations, or create Secrets.

## Before any preview or deployment

- Choose an existing cluster and an existing namespace dedicated to this stack. Pulumi
  manages the six Deployments and Services, seven service accounts, gateway ConfigMap,
  and ingestion CronJob in that namespace. Avoid resources already managed by another
  stack or Kustomize; adoption and migration require a separate plan.
- Configure and verify Workload Identity Federation for GKE and its IAM bindings.
  Supply a Google service account email for each of the six application service
  accounts: `mi-core`, `mi-gametime`, `mi-gameplan`, `mi-gamehut`, `mi-playerintel`,
  and `mi-playerintel-ingest`. The gateway does not receive a cloud identity.
- Provision the Kubernetes Secrets `mi-database-auth`, `mi-core-config`,
  `mi-playerintel-reader-config`, and `mi-playerintel-ingest-config` separately in
  that namespace. Follow the service configuration and database setup documentation;
  this stack only references the Secrets. Do not put secret contents in these manifests
  or stack configuration.
- Configure Cloud SQL connectivity and access, application settings, Cloud Tasks
  reachability and authentication, Vertex/RAG resources, feed permissions, and
  database migrations and grants independently as applicable. Validate ingress and
  authentication separately: all Services are internal and no ingress is created.
- Publish the MI split API image and a compatible unprivileged nginx image accessible
  to the cluster. Both image references must be pinned by SHA-256 digest.

The ingestion CronJob is **always suspended** by this stack. Activating a schedule
requires a separate reviewed change after the prerequisites and feed permissions
are verified. The stack does not configure or use the local kind AI overlay.

## Configuration

Install the Pulumi CLI and Python/uv, initialize a separate stack and configure:

| Key | Meaning |
| --- | --- |
| `namespace` | Existing Kubernetes namespace dedicated to these workloads |
| `apiImage` | MI API image pinned as `registry/image@sha256:<digest>` |
| `gatewayImage` | Compatible nginx image pinned by digest |
| `serviceAccounts` | JSON object mapping the six workload account names to Google service account emails |
| `kubeconfig` | Explicit kubeconfig for the intended cluster; set as a Pulumi secret |

Use your organization's protected Pulumi state backend. Kubeconfig can contain
credentials and is stored as a Pulumi secret; protect both the backend and local
configuration files. Do not commit credentials. Ensure the kubeconfig's current
context is the intended GKE cluster. Configuring the provider does not independently
verify that a kubeconfig points to GKE; never use the local kind kubeconfig by mistake.

After review, use `pulumi preview` against the intended cluster before any separately
authorized `pulumi up`. A preview can contact the cluster and state backend. It does
not validate runtime IAM, database connectivity, or service health.

## Offline tests

From this directory, run:

```sh
uv run --python 3.11 --frozen python -m unittest discover -s tests -v
```

The tests use Pulumi mocks and do not contact a cluster. They cover rendered workload
and identity settings, image pins, Secret references, gateway config, and the suspended
CronJob. Mock tests do not replace a real preview or rollout validation.
