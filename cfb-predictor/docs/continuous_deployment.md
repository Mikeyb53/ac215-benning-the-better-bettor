# Continuous deployment

The [deployment workflow](../../.github/workflows/cfb-predictor-deploy.yml) uses separate targets.
CFB changes on `main` deploy to both projects. Market Intelligence or SQL changes deploy only to
`ac215-l3d-labs`; SQL changes do not themselves apply database migrations.

```mermaid
flowchart LR
    M["Push to main"] --> T["CFB tests"]
    M --> MI["MI tests, for ac215 only"]
    T --> B["bettor-project: CFB Cloud Run"]
    T --> A["ac215-l3d-labs: five Cloud Run services"]
    MI --> A
    B -->|"GKE_ENABLED = true"| G["GKE"]
```

| Job | What it does |
|---|---|
| `tests` | Runs the complete CFB test workflow for either target |
| `market-tests` | Runs Market Intelligence lint and PostgreSQL-backed tests only when deploying to ac215 |
| `deploy bettor-project to Cloud Run` | Uses `deploy_cloud_run.sh` for the four CFB services; does not wait for MI tests |
| `deploy ac215-l3d-labs to Cloud Run` | Builds and stages MI and the four CFB services, checks health, then promotes them in dependency order |
| `deploy to GKE` | Preserves the existing opt-in `bettor-project` GKE deployment |

**Run workflow** offers `cloud-run`, `gke`, or `both` for bettor-project, `ac215` for the five
ac215 services, or `all` for both Cloud Run targets. The latter does not deploy GKE.

## ac215 prerequisites and rollout behavior

Create the GitHub environment `ac215-production` and set its variables `AC215_WIF_PROVIDER`,
`AC215_DEPLOYER_SA`, and `AC215_AR_REPO`. Configure the provider to trust only the intended repository
and release ref/environment. Grant the deployer rights to push images, deploy and route the five
existing services, act as their runtime identities, and invoke their private health endpoints.
The workflow passes `AC215_DEPLOYER_SA` to the release script as `DEPLOYER_SA`. Private health checks
use `gcloud auth print-identity-token --impersonate-service-account="$DEPLOYER_SA"` with the canonical
service URL as audience, even when calling a tagged revision URL. Explicit impersonation is required
because the active WIF credentials are not service-account key credentials. Grant the deployer
`roles/iam.serviceAccountTokenCreator` on itself so it can mint these ID tokens; retain the federated
principal's `roles/iam.workloadIdentityUser` binding on the deployer.
These IAM settings, the registry, and all five services must already exist; the workflow creates none
of them. Do not copy the bettor-project identity or run its setup script against ac215 without review.

Before enabling production releases, compare each existing service's image, environment, secrets,
identity, IAM, traffic, and source against the approved commit. Test WIF and private tagged-URL health
checks in a non-production environment. The script updates only each image, preserving the existing
runtime configuration; it requires exactly one revision at 100% before staging, records rollback
revisions, and stops if traffic changes during staging. Staged health checks are not authenticated
subscriber or report-processing end-to-end tests. Promotions across services are not atomic: if one
fails, inspect the run summary and route already-promoted services back to their recorded revisions
when compatible. No schema migration, model release, scheduler, queue, or odds-pipeline deployment
is performed.

Pushes to `main` automatically start these jobs once this workflow is merged. Environment protection
rules can require approval; without them promotion is automatic. Do not merge until the identity,
permissions, runtime baseline and rollback plan are ready. Manual deployments outside the workflow
are not serialized by its concurrency group.

## Access to Google Cloud

The workflow signs in with **Workload Identity Federation**: GitHub gives each run a short-lived
OIDC token, which Google exchanges for credentials of the `bettor-deployer` service account. Only
workflows in the repositories listed in the identity provider's condition can do this, and no key is
stored anywhere. The provider's name and the account's email are written in the workflow's `env`
(`WIF_PROVIDER`, `DEPLOYER_SA`): they aren't secrets, and they work only for the listed repositories.
Repository variables `GCP_WORKLOAD_IDENTITY_PROVIDER` and `GCP_DEPLOYER_SA` override them, for example
to deploy to another Google project. So a repository needs no settings for CD; on a personal-account
repository, where only the owner can set variables, that matters.

`bettor-deployer` can deploy Cloud Run services and the GKE cluster, push images, read the app's
secrets (Pulumi copies them into the cluster), use Pulumi's state bucket and KMS key, and manage IAM
on the three app service accounts only.

## Setup

Once, as a project owner, from `cfb-predictor/` (after `setup_cloud_run.sh` and `setup_gke.sh`):

```bash
bash scripts/setup_github_deploy.sh
```

It creates the identity pool, the GitHub provider and `bettor-deployer`, and also sets the two
optional variables with `gh` where you have admin rights. It trusts the fork and the team
repository by default. To change that, list every repository that should deploy: a rerun
rewrites the provider's condition from `GITHUB_REPOS`, so a repository left out is locked out.

```bash
GITHUB_REPOS="Mikeyb53/ac215-benning-the-better-bettor leewaylee365/ac215-benning-the-better-bettor" \
  bash scripts/setup_github_deploy.sh
```

To have merges update the cluster too, the repository's owner can set the variable `GKE_ENABLED` to
`true` (`gh variable set GKE_ENABLED --body true`), and delete it before destroying the cluster.
Without it, anyone with write access deploys to GKE with **Run workflow** (target `gke` or `both`).
