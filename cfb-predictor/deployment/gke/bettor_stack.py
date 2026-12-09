"""The Better Bettor on GKE Autopilot, as a Pulumi program.

What it creates:
- an Autopilot cluster (Google manages the nodes; Workload Identity and the Cloud Storage FUSE
  driver are built in)
- Qdrant as its own StatefulSet with a persistent disk, so the orchestrator no longer holds the
  vector store in memory and can run as several replicas
- the four app services as Deployments, with the same images, buckets and secrets as Cloud Run;
  the Kubernetes Service names match the Docker Compose names, so the apps' default URLs just work
- HorizontalPodAutoscalers on the orchestrator, the regression service and the web app
- one public entry point: the web app behind a load balancer; nginx forwards /api/* to the
  orchestrator inside the cluster, so the API, ETL, regression and Qdrant have no public address

Images are built and pushed by scripts/deploy_gke.sh; IMAGE_TAG picks the tag.
"""
import os

import pulumi
import pulumi_gcp as gcp
import pulumi_kubernetes as k8s
from pulumi_kubernetes.apps.v1 import (DeploymentSpecArgs, StatefulSetSpecArgs)
from pulumi_kubernetes.autoscaling.v2 import (CrossVersionObjectReferenceArgs,
                                              HorizontalPodAutoscalerBehaviorArgs,
                                              HorizontalPodAutoscalerSpecArgs, HPAScalingRulesArgs,
                                              MetricSpecArgs, MetricTargetArgs,
                                              ResourceMetricSourceArgs)
from pulumi_kubernetes.core.v1 import (ContainerArgs, ContainerPortArgs, CSIVolumeSourceArgs,
                                       EnvVarArgs, EnvVarSourceArgs, HTTPGetActionArgs,
                                       PersistentVolumeClaimArgs, PersistentVolumeClaimSpecArgs,
                                       PodSpecArgs, PodTemplateSpecArgs, ProbeArgs,
                                       ResourceRequirementsArgs, SecretKeySelectorArgs,
                                       ServicePortArgs, ServiceSpecArgs, VolumeArgs,
                                       VolumeMountArgs, VolumeResourceRequirementsArgs)
from pulumi_kubernetes.meta.v1 import LabelSelectorArgs, ObjectMetaArgs

cfg = pulumi.Config()
PROJECT = pulumi.Config("gcp").require("project")
REGION = pulumi.Config("gcp").get("region") or "us-central1"
NAMESPACE = "bettor"
TAG = os.environ.get("IMAGE_TAG") or cfg.require("imageTag")
REGISTRY = f"{REGION}-docker.pkg.dev/{PROJECT}/{cfg.get('arRepo') or 'better-bettor'}"
DATA_BUCKET = cfg.get("dataBucket") or f"{PROJECT}-app-data"
ML_BUCKET = cfg.get("mlBucket") or f"{PROJECT}-ml"
PLANS_BUCKET = cfg.get("plansBucket") or f"{PROJECT}-weekly-plans"
ANTHROPIC_MODEL = cfg.get("anthropicModel") or "claude-sonnet-5-5"
EXA_NEWS = cfg.get_bool("exaNews")
EXA_NEWS = True if EXA_NEWS is None else EXA_NEWS     # recent team news, if setup stored an Exa key
ORCHESTRATOR_MAX = cfg.get_int("orchestratorMaxReplicas") or 5
QDRANT_IMAGE = "qdrant/qdrant:v1.12.4"                 # matches docker-compose.yml and qdrant-client 1.12


def image(name: str) -> str:
    return f"{REGISTRY}/{name}:{TAG}"


# --- The cluster ----------------------------------------------------------------------------------
container_api = gcp.projects.Service("container-api", project=PROJECT,
                                     service="container.googleapis.com", disable_on_destroy=False)

cluster = gcp.container.Cluster(
    "bettor-cluster",
    name="bettor-cluster",
    project=PROJECT,
    location=REGION,
    enable_autopilot=True,
    deletion_protection=False,      # so `pulumi destroy` can remove it between demos
    opts=pulumi.ResourceOptions(depends_on=[container_api]),
)


def make_kubeconfig(args) -> str:
    name, endpoint, ca = args
    return f"""apiVersion: v1
kind: Config
clusters:
- name: {name}
  cluster:
    certificate-authority-data: {ca}
    server: https://{endpoint}
contexts:
- name: {name}
  context:
    cluster: {name}
    user: {name}
current-context: {name}
users:
- name: {name}
  user:
    exec:
      apiVersion: client.authentication.k8s.io/v1beta1
      command: gke-gcloud-auth-plugin
      installHint: Install gke-gcloud-auth-plugin (gcloud components install gke-gcloud-auth-plugin)
      provideClusterInfo: true
"""


kubeconfig = pulumi.Output.all(cluster.name, cluster.endpoint,
                               cluster.master_auth.cluster_ca_certificate).apply(make_kubeconfig)
provider = k8s.Provider("gke", kubeconfig=kubeconfig)
namespace = k8s.core.v1.Namespace("bettor", metadata=ObjectMetaArgs(name=NAMESPACE),
                                  opts=pulumi.ResourceOptions(provider=provider))
in_namespace = pulumi.ResourceOptions(provider=provider, depends_on=[namespace])


def meta(name: str, **kwargs) -> ObjectMetaArgs:
    return ObjectMetaArgs(name=name, namespace=NAMESPACE, labels={"app": name}, **kwargs)


# --- Identities: each pod runs as the Google service account its Cloud Run service uses ------------
# Those accounts (scripts/setup_cloud_run.sh) already hold the bucket and secret roles, so GKE needs
# only the Workload Identity link from the Kubernetes service account to the Google one.
def workload_account(ksa: str, gsa: str) -> k8s.core.v1.ServiceAccount:
    email = f"{gsa}@{PROJECT}.iam.gserviceaccount.com"
    link = gcp.serviceaccount.IAMMember(
        f"{ksa}-workload-identity",
        service_account_id=f"projects/{PROJECT}/serviceAccounts/{email}",
        role="roles/iam.workloadIdentityUser",
        member=f"serviceAccount:{PROJECT}.svc.id.goog[{NAMESPACE}/{ksa}]",
        opts=pulumi.ResourceOptions(depends_on=[cluster]),   # the cluster creates the identity pool
    )
    return k8s.core.v1.ServiceAccount(
        ksa, metadata=meta(ksa, annotations={"iam.gke.io/gcp-service-account": email}),
        opts=pulumi.ResourceOptions(provider=provider, depends_on=[namespace, link]))


etl_account = workload_account("etl-worker", "bettor-etl")
regression_account = workload_account("regression-service", "bettor-regression")
orchestrator_account = workload_account("orchestrator", "bettor-orchestrator")


# --- Secrets: copied from Secret Manager into Kubernetes Secrets; encrypted in Pulumi's state -----
def secret_value(name: str) -> pulumi.Output[str]:
    version = gcp.secretmanager.get_secret_version_output(project=PROJECT, secret=name)
    return pulumi.Output.secret(version.secret_data)


orchestrator_keys = {"ANTHROPIC_API_KEY": "anthropic-api-key", "ACCESS_CODE": "app-access-code"}
if EXA_NEWS:
    orchestrator_keys["EXA_API_KEY"] = "exa-api-key"
orchestrator_secret = k8s.core.v1.Secret(
    "orchestrator-secrets", metadata=meta("orchestrator-secrets"),
    string_data={key: secret_value(name) for key, name in orchestrator_keys.items()},
    opts=in_namespace)
etl_secret = k8s.core.v1.Secret(
    "etl-secrets", metadata=meta("etl-secrets"),
    string_data={"CFBD_API_KEY": secret_value("cfbd-api-key")}, opts=in_namespace)


def secret_env(secret_name: str, keys) -> list[EnvVarArgs]:
    return [EnvVarArgs(name=key, value_from=EnvVarSourceArgs(
        secret_key_ref=SecretKeySelectorArgs(name=secret_name, key=key))) for key in keys]


# --- Cloud Storage buckets mounted as folders, as on Cloud Run --------------------------------------
def bucket_volume(name: str, bucket: str, read_only: bool, only_dir: str | None = None) -> VolumeArgs:
    options = "implicit-dirs" + (f",only-dir={only_dir}" if only_dir else "")
    return VolumeArgs(name=name, csi=CSIVolumeSourceArgs(
        driver="gcsfuse.csi.storage.gke.io", read_only=read_only,
        volume_attributes={"bucketName": bucket, "mountOptions": options}))


DATA_RW = bucket_volume("data", DATA_BUCKET, read_only=False)            # the ETL writes complete_df.csv
DATA_RO = bucket_volume("data", DATA_BUCKET, read_only=True)
PRODUCTION = bucket_volume("production", ML_BUCKET, read_only=True, only_dir="production")
DATA_MOUNT = VolumeMountArgs(name="data", mount_path="/app/data")
PRODUCTION_MOUNT = VolumeMountArgs(name="production", mount_path="/app/production", read_only=True)


# --- An app service: a Deployment plus a Service with the same name --------------------------------
PROBE_TIMEOUT = 5   # seconds for /health to answer before a readiness or liveness check fails


def app_service(name: str, image_name: str, port: int, *, cpu: str, memory: str,
                env: dict[str, str] | None = None, secrets: list[EnvVarArgs] | None = None,
                volumes: list[VolumeArgs] | None = None, mounts: list[VolumeMountArgs] | None = None,
                account: k8s.core.v1.ServiceAccount | None = None, health: str = "/health",
                public: bool = False):
    labels = {"app": name}
    probe = HTTPGetActionArgs(path=health, port=port)
    container = ContainerArgs(
        name=name,
        image=image(image_name),
        ports=[ContainerPortArgs(container_port=port)],
        env=[EnvVarArgs(name=k, value=v) for k, v in (env or {}).items()] + (secrets or []),
        # Autopilot bills by request; equal limits keep each pod's share predictable for the HPA.
        resources=ResourceRequirementsArgs(requests={"cpu": cpu, "memory": memory},
                                           limits={"cpu": cpu, "memory": memory}),
        # Loading the model or the embedding model can take a while on a cold pod.
        startup_probe=ProbeArgs(http_get=probe, period_seconds=5, failure_threshold=36),
        # A pod busy with CPU work (the orchestrator's Monte Carlo) answers /health slowly. With
        # Kubernetes' default 1 s timeout the load test had busy pods killed and 502s returned.
        readiness_probe=ProbeArgs(http_get=probe, period_seconds=10, timeout_seconds=PROBE_TIMEOUT),
        liveness_probe=ProbeArgs(http_get=probe, period_seconds=20, failure_threshold=3,
                                 timeout_seconds=PROBE_TIMEOUT),
        volume_mounts=mounts,
    )
    annotations = {"gke-gcsfuse/volumes": "true"} if volumes else None   # adds the FUSE sidecar
    deployment = k8s.apps.v1.Deployment(
        name, metadata=meta(name),
        # No replica count: the HorizontalPodAutoscaler owns it (1 at the start).
        spec=DeploymentSpecArgs(
            selector=LabelSelectorArgs(match_labels=labels),
            template=PodTemplateSpecArgs(
                metadata=ObjectMetaArgs(labels=labels, annotations=annotations),
                spec=PodSpecArgs(
                    service_account_name=account.metadata.name if account else None,
                    containers=[container],
                    volumes=volumes,
                    termination_grace_period_seconds=30,
                ),
            ),
        ),
        opts=in_namespace)
    service = k8s.core.v1.Service(
        name, metadata=meta(name),
        spec=ServiceSpecArgs(type="LoadBalancer" if public else "ClusterIP", selector=labels,
                             ports=[ServicePortArgs(port=80 if public else port, target_port=port)]),
        opts=in_namespace)
    return deployment, service


def autoscale(name: str, deployment: k8s.apps.v1.Deployment, max_replicas: int,
              cpu_percent: int = 60) -> k8s.autoscaling.v2.HorizontalPodAutoscaler:
    """Adds pods when average CPU passes cpu_percent of the request; removes them a minute after
    the load drops (short, so the scaling demo shows both directions)."""
    return k8s.autoscaling.v2.HorizontalPodAutoscaler(
        name, metadata=meta(name),
        spec=HorizontalPodAutoscalerSpecArgs(
            scale_target_ref=CrossVersionObjectReferenceArgs(api_version="apps/v1",
                                                             kind="Deployment", name=name),
            min_replicas=1,
            max_replicas=max_replicas,
            metrics=[MetricSpecArgs(type="Resource", resource=ResourceMetricSourceArgs(
                name="cpu", target=MetricTargetArgs(type="Utilization",
                                                    average_utilization=cpu_percent)))],
            behavior=HorizontalPodAutoscalerBehaviorArgs(
                scale_down=HPAScalingRulesArgs(stabilization_window_seconds=60)),
        ),
        opts=pulumi.ResourceOptions(provider=provider, depends_on=[deployment]))


# --- Qdrant: its own pod and disk ----------------------------------------------------------------
# The Service name vector-db matches Docker Compose, so the orchestrator's default QDRANT_URL works.
qdrant_labels = {"app": "vector-db"}
qdrant = k8s.apps.v1.StatefulSet(
    "vector-db", metadata=meta("vector-db"),
    spec=StatefulSetSpecArgs(
        service_name="vector-db",
        replicas=1,
        selector=LabelSelectorArgs(match_labels=qdrant_labels),
        template=PodTemplateSpecArgs(
            metadata=ObjectMetaArgs(labels=qdrant_labels),
            spec=PodSpecArgs(containers=[ContainerArgs(
                name="qdrant",
                image=QDRANT_IMAGE,
                ports=[ContainerPortArgs(container_port=6333)],
                resources=ResourceRequirementsArgs(requests={"cpu": "500m", "memory": "1Gi"},
                                                   limits={"cpu": "500m", "memory": "1Gi"}),
                readiness_probe=ProbeArgs(http_get=HTTPGetActionArgs(path="/readyz", port=6333),
                                          period_seconds=10),
                volume_mounts=[VolumeMountArgs(name="storage", mount_path="/qdrant/storage")],
            )]),
        ),
        volume_claim_templates=[PersistentVolumeClaimArgs(
            metadata=ObjectMetaArgs(name="storage"),
            spec=PersistentVolumeClaimSpecArgs(
                access_modes=["ReadWriteOnce"],
                resources=VolumeResourceRequirementsArgs(requests={"storage": "10Gi"}))),
        ],
    ),
    opts=in_namespace)
qdrant_service = k8s.core.v1.Service(
    "vector-db", metadata=meta("vector-db"),
    spec=ServiceSpecArgs(selector=qdrant_labels, ports=[ServicePortArgs(port=6333, target_port=6333)]),
    opts=in_namespace)


# --- The app ------------------------------------------------------------------------------------
# One replica: it writes the shared complete_df.csv, and a refresh is rare.
etl, _ = app_service(
    "etl-worker", "bettor-etl", 8001, cpu="500m", memory="1Gi",
    env={"LOG_FORMAT": "json"},
    secrets=secret_env("etl-secrets", ["CFBD_API_KEY"]),
    volumes=[DATA_RW], mounts=[DATA_MOUNT], account=etl_account)

regression, _ = app_service(
    "regression-service", "bettor-regression", 8002, cpu="1", memory="2Gi",
    env={"LOG_FORMAT": "json", "DATA_PATH": "/app/data/complete_df.csv",
         "MODEL_DIR": "/app/production", "MODEL_FILE": "model.joblib"},
    volumes=[DATA_RO, PRODUCTION], mounts=[DATA_MOUNT, PRODUCTION_MOUNT], account=regression_account)

orchestrator, _ = app_service(
    "orchestrator", "bettor-orchestrator", 8000, cpu="1", memory="2Gi",
    env={"LOG_FORMAT": "json",
         # Inside the cluster: plain HTTP to the other Services, no ID tokens (SERVICE_AUTH unset).
         "QDRANT_URL": "http://vector-db:6333",
         "ETL_URL": "http://etl-worker:8001",
         "REGRESSION_URL": "http://regression-service:8002",
         "GCS_BUCKET": PLANS_BUCKET,
         "ANTHROPIC_MODEL": ANTHROPIC_MODEL,
         "DATA_DIR": "/app/data",
         "CALIBRATION_PATH": "/app/production/calibration.json"},
    secrets=secret_env("orchestrator-secrets", list(orchestrator_keys)),
    volumes=[DATA_RO, PRODUCTION], mounts=[DATA_MOUNT, PRODUCTION_MOUNT],
    account=orchestrator_account)

web, web_service = app_service(
    "web", "bettor-web", 80, cpu="250m", memory="512Mi",
    env={"API_UPSTREAM": "http://orchestrator:8000"}, health="/", public=True)

autoscale("orchestrator", orchestrator, ORCHESTRATOR_MAX)
autoscale("regression-service", regression, 3)
autoscale("web", web, 3)

pulumi.export("cluster", cluster.name)
pulumi.export("namespace", NAMESPACE)
pulumi.export("image_tag", TAG)
app_url = web_service.status.apply(
    lambda s: f"http://{s.load_balancer.ingress[0].ip}"
    if s and s.load_balancer and s.load_balancer.ingress else "pending")
pulumi.export("app_url", app_url)
pulumi.export("kubeconfig", pulumi.Output.secret(kubeconfig))
