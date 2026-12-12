# Plan: GKE for ac215-l3d-labs

This is a plan, not an implemented deployment. The existing Pulumi `dev` stack
and GKE workflow target `bettor-project`; they must not be reused or overwritten
for this project. A read-only check on 2026-12-09 found no GKE clusters in
`ac215-l3d-labs`; it did not establish whether an unused Pulumi state exists.

## Recommended approach

Start with a separate GKE staging deployment in `ac215-l3d-labs` and keep the
existing Cloud Run application unchanged. First deploy CFB Predictor on GKE and
connect it to a private Market Intelligence Cloud Run service. Consider moving
Market Intelligence to GKE only after that integration is validated.

```mermaid
flowchart LR
    User["Browser"] --> LB["HTTPS load balancer"]
    LB --> Web["GKE: CFB web"]
    Web --> Orch["GKE: orchestrator"]
    Orch --> ETL["GKE: ETL"]
    Orch --> Reg["GKE: regression"]
    Orch --> Q["GKE: Qdrant"]
    Orch -->|"Service identity and user token"| MI["Cloud Run: Market Intelligence"]
    MI --> SQL[("Cloud SQL")]
    MI --> Tasks["Cloud Tasks"]
    MI --> RAG["Vertex AI / RAG"]
```

## 1. Decisions and cost

1. Decide whether GKE is for staging, demonstration, production, or an eventual
   Cloud Run replacement.
2. Select a region after confirming Cloud SQL location, regional quota,
   networking and latency. Cloud Run has historically used `us-east1`.
3. Use GKE Autopilot initially, consistent with the existing Pulumi program.
4. Choose whether staging gets its own MI service and Cloud SQL instance or
   database. Prefer isolated staging data; only use production data with
   explicit authorization and safeguards.
5. Estimate cluster management, always-running pod requests, load balancing,
   disks, Cloud SQL, logging, networking and provider API costs. Set a budget
   and alerts; alerts are not hard spending caps.

**Gate:** approve scope, regional design, data access, budget and owner.

## 2. Separate Pulumi stack and configuration

Create a separate stack, for example `ac215-staging`, with an independent state
backend and KMS encryption key. Configure `gcp:project` as `ac215-l3d-labs`,
the chosen region, registry, buckets, service identities, secret names and
immutable image digests. Restrict state and KMS access; enable bucket versioning
and public-access prevention. Never put plaintext credentials in Git.

Update [bettor_stack.py](../deployment/gke/bettor_stack.py) and its tests to
make project-specific settings explicit. The current program assumes
`bettor-project`-style service accounts, buckets and secret names, a fixed
calibration path, a public HTTP load balancer, and no Market Intelligence
integration. Preserve ac215's legacy paper-mode behavior unless an approved,
compatible model and calibration have been validated.

Review [setup_gke.sh](../scripts/setup_gke.sh) and
[gke_common.sh](../scripts/gke_common.sh) before use: they provision resources
and default to `bettor-project`. Run Pulumi tests and inspect a preview before
approval. The preview must not modify the other project or existing Cloud Run
services.

## 3. GKE infrastructure

1. Check quotas and enable only the required APIs.
2. Provision the cluster, namespace, VPC/subnets, outbound connectivity and
   Artifact Registry access.
3. Add the four CFB Deployments and internal Services, scaling, resource
   requests, rollout controls and health checks.
4. Add Qdrant with an internal Service, persistent disk, backup and recovery
   procedure. Decide whether staging starts empty or receives an authorized,
   verified copy of vectors. A single replica is not highly available.
5. Use an approved HTTPS ingress/load balancer with domain, certificate and
   access restrictions; do not rely on the current example's public HTTP
   endpoint. Restrict internal traffic appropriately.
6. Configure logs, monitoring and alerts. For production, review deletion
   protection: the current example disables it for demos.

**Gate:** infrastructure is healthy, HTTPS works and private services are not
unintentionally exposed.

## 4. Identities, secrets and IAM

Use GitHub OIDC/Workload Identity Federation for the deployer and Workload
Identity Federation for GKE workloads. Avoid service-account key files and
grant the minimum permissions required at the appropriate resource scope.

| Identity | Intended access |
|---|---|
| GitHub/Pulumi deployer | Approved infrastructure, registry, Kubernetes, state and KMS operations |
| ETL workload | CFBD secret and approved data-bucket writes |
| Regression workload | Approved data and model reads |
| Orchestrator workload | Required secrets and plans; invoke private MI Cloud Run service |
| Web workload | No database or application-secret access |
| MI workload, if moved to GKE | Cloud SQL connection/login and database grants; content, Vertex AI and task access |
| Task invoker | Invoke only intended task endpoints |

Grant the GKE orchestrator's identity Cloud Run invoker access on the specific
MI service. Verify that its service identity token and the subscriber's Google
token are both handled correctly by the
[subscriber proxy](../src/orchestrator/app/subscriber_proxy.py).

The existing stack copies Secret Manager values into Kubernetes Secrets through
Pulumi. Protect both state and Kubernetes secret access, and evaluate a managed
secret-mounting approach. Do not copy secret values into configuration files.

## 5. Market Intelligence and Cloud SQL

### First phase: keep MI on Cloud Run

The GKE orchestrator calls an IAM-protected MI service, which continues to use
Cloud SQL, Cloud Tasks, RAG and its existing runtime. Register the new GKE
frontend HTTPS origin with the OAuth client. Prefer a separate staging MI
service and database so staging tests cannot write production plans.

### Later option: move MI to GKE

Add an MI Deployment and internal Service, preserving required runtime
configuration. Design authentication for subscriber and analyst calls,
report-processing tasks, optional replay scheduling, Vertex AI and storage.

The existing [database factory](../../market-intelligence/src/market_intelligence/shared/database.py)
uses the Cloud SQL Python Connector and IAM database authentication. For GKE:

1. Select the connection path and verify VPC routing, DNS, connector access and
   the Cloud SQL Admin API.
2. Implement and test explicit private-IP selection if required: the current
   connector call does not configure a private IP type.
3. Grant connection and IAM database-login permissions plus separate,
   least-privilege PostgreSQL roles.
4. Size database connections and pooling for the maximum MI replica count.
5. Keep migration/admin credentials separate from the runtime; test backups and
   restore before production writes. Do not apply migrations as an incidental
   app deployment.

Cloud Tasks needs an appropriately restricted, reachable HTTPS endpoint: a
Kubernetes ClusterIP alone is not a public Cloud Tasks HTTP target. Alternatively,
keep the worker on Cloud Run. Configure and test the target URL, OIDC audience,
invoker identity, token minting, retry and duplicate-delivery behavior. The
current MI worker validates both the audience and service-account identity.

## 6. CI/CD

1. Keep `bettor-project` and ac215 GKE jobs separate, with distinct identities,
   stack names, state backends and image settings.
2. Build from a reviewed commit and deploy immutable image digests.
3. Run CFB tests for either project; run Market Intelligence tests for ac215
   releases as agreed. Include Pulumi tests and review its preview.
4. Begin with manually triggered staging deployment. Consider automation only
   after validating identities, infrastructure previews, rollout and rollback.
5. Protect production with a GitHub environment and explicit approval for
   infrastructure changes.
6. Keep database migrations, model releases and scheduler changes as separate
   controlled operations.

The existing `GKE_ENABLED` switch controls the `bettor-project` GKE job; it
must not implicitly create an ac215 cluster.

## 7. Verification and cutover

Before production, verify:

- All CFB pods and Qdrant are healthy, with correct data, model and paper-mode
  configuration; Qdrant survives restart and can be restored.
- HTTPS, DNS, OAuth origin, subscriber login, user isolation, Gameplan save and
  Gamehut results work with test accounts.
- GKE can invoke MI and unauthorized calls fail.
- If MI is on GKE, Cloud SQL IAM, report processing, Cloud Tasks OIDC, retries
  and RAG citations work.
- Load, resource consumption, alerts, backups and recovery meet the approved
  criteria.

Capture existing Cloud Run revisions and configuration, validate GKE without
changing the production domain, then approve a controlled traffic shift.
Monitor errors, latency, database connections and cost. Keep Cloud Run available
through the rollback window and verify signed-in production flows after cutover.
Routing rollback alone does not undo database writes.
