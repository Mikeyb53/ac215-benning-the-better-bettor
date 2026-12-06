# Continuous deployment

Every change to the app that merges into `main` is tested and then deployed, with no one running a
script: [.github/workflows/cfb-predictor-deploy.yml](../../.github/workflows/cfb-predictor-deploy.yml).

```mermaid
flowchart LR
    M["Merge to main"] --> T["tests<br/>(the whole CI workflow)"]
    T -->|"pass"| CR["Cloud Run<br/>build, push, deploy"]
    CR -->|"GKE_ENABLED = true"| G["GKE<br/>pulumi up"]
    T -->|"fail"| X["nothing deploys"]
```

| Job | What it does |
|---|---|
| `tests` | Runs [cfb-predictor-tests.yml](../../.github/workflows/cfb-predictor-tests.yml) in full: lint, every suite with its coverage floor, the frontend and the end-to-end test. On `main` this replaces the test workflow's own run |
| `deploy to Cloud Run` | `scripts/deploy_cloud_run.sh`: builds the four images tagged with the commit, pushes them and deploys them, so the live app always matches `main` |
| `deploy to GKE` | `pulumi up` on the `dev` stack with the same images. Runs only while the repository variable `GKE_ENABLED` is `true`, so a merge never recreates a cluster that was destroyed to save money |

**Run workflow** on the Actions tab deploys by hand to Cloud Run, GKE or both, for example to bring
the cluster back for a demo.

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
