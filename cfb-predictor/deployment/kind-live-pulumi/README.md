# Live local kind workloads under Pulumi

This project manages the existing `bettor` and `mi-development` application
workloads on `kind-bettor-local` in two stacks. It renders the CFB kind manifests
and MI's `kind-playerintel-scheduled` Kustomize overlay. It is an **in-place
workload stack**, not a kind cluster provisioner or a GKE deployment. The cluster,
namespaces, Kubernetes Secrets, images and infrastructure outside those manifests
must already exist.

The MI overlay uses the real development database, Google credentials, Vertex AI
and the dedicated PlayerIntel RAG corpus. Its six-hour ingestion job is enabled
and can incur charges and write to development resources. See
[development setup](../../../market-intelligence/deploy/split/kind-dev/README.md)
and [PlayerIntel setup](../../../market-intelligence/deploy/split/kind-playerintel/README.md)
for credentials, permissions and other prerequisites.

## Current local stacks

The imported stacks are `cfb-live` and `mi-live`. Their local backend, encryption
passphrase file and Pulumi plugin home are under
`/Users/liweili/.copilot/session-state/4d6775cb-a239-437e-ac22-e7b9deb0434f/files/kind-pulumi-state`.
The kubeconfig is
`/Users/liweili/.copilot/session-state/4d6775cb-a239-437e-ac22-e7b9deb0434f/files/bettor-kind.kubeconfig`.
These session paths are machine-specific: back up or deliberately migrate the
backend, passphrase and kubeconfig to a private, durable location before clearing
session files. Losing the passphrase prevents decrypting Pulumi state. Restrict
access to these files; the kubeconfig and local ADC Kubernetes Secret are sensitive.
The Pulumi provider stores the kubeconfig as an encrypted secret; it does not
read or manage the application Kubernetes Secrets.

For the current environment, run from this directory:

```sh
export PULUMI_HOME=/Users/liweili/.copilot/session-state/4d6775cb-a239-437e-ac22-e7b9deb0434f/files/kind-pulumi-state/home
export PULUMI_CONFIG_PASSPHRASE_FILE=/Users/liweili/.copilot/session-state/4d6775cb-a239-437e-ac22-e7b9deb0434f/files/kind-pulumi-state/passphrase
pulumi preview --stack mi-live
pulumi preview --stack cfb-live
```

The Pulumi backend selection is stored in `PULUMI_HOME`; if needed, log in to
the existing local backend with `pulumi login file://<absolute-backend-path>`.
Review the preview before running `pulumi up --stack <stack>`. Avoid applying
the same resources with Kustomize or another stack; Pulumi now owns them.
The CFB PVCs and vector-db StatefulSet are protected against deletion and
replacement. Kubernetes-assigned PVC binding fields and selected StatefulSet
defaults are ignored to prevent accidental replacements; changes to those
fields require a separate migration plan. The StatefulSet's volume-claim
template is also ignored. Its individual generated PVC is managed by Kubernetes.

Each stack has local, git-ignored `Pulumi.<stack>.yaml` settings for `component`,
`kubeconfigPath`, `importExisting` and `serviceIPs`. `serviceIPs` records the
existing Services' allocated cluster IPs to prevent replacements. The migration
is complete and `importExisting` must remain `false`; do not rerun imports
against resources already in the state. If rebuilding a cluster, existing IPs,
Secrets and state must be reconciled in a separate reviewed procedure—do not
blindly reuse this configuration or delete protected PVCs.

Optionally set `imageOverrides` as a map from Deployment name to a tagged local
image already loaded into kind. This allows targeted rollouts without changing
the other services sharing the base image. Use a fresh tag for each build,
load it onto the node before `pulumi preview`/`pulumi up`, and retain the prior
image to support rollback. The overrides do not change the ingestion CronJob.

The original web app is available at `http://localhost:3000` and the MI gateway
at `http://127.0.0.1:18080` while kind is running. The old fixture namespaces
remain separate. Their duplicate orchestrator was manually scaled to zero to
allow the live rollout to fit; a future fixture stack update can restore it and
may cause memory pressure.

## Checks

```sh
uv run --frozen python -m unittest discover -s tests -v
pulumi preview --stack mi-live --expect-no-changes
pulumi preview --stack cfb-live --expect-no-changes
```

Passing previews and health checks does not verify a Google sign-in session or
an authenticated askDilzafer response. Those need an authorized subscriber and may
use billable services. Never use `pulumi destroy` or delete the kind cluster
without a separate data-retention and backup decision.
