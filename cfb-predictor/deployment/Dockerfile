# The deployment container: gcloud, kubectl, the GKE auth plugin, Pulumi and uv, so deploying works
# the same from Windows, macOS, Linux or GitHub Actions. scripts/setup_gke.sh, deploy_gke.sh and
# gke_shell.sh run it with the repository mounted at /app and your gcloud credentials mounted read-only.
FROM python:3.12-slim-bookworm

ARG PULUMI_VERSION=3.277.0

RUN apt-get update \
 && apt-get install -y --no-install-recommends curl ca-certificates gnupg \
 && curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg \
      | gpg --dearmor -o /usr/share/keyrings/cloud.google.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" \
      > /etc/apt/sources.list.d/google-cloud-sdk.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends google-cloud-cli google-cloud-cli-gke-gcloud-auth-plugin kubectl \
 && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://get.pulumi.com | sh -s -- --version "${PULUMI_VERSION}"
COPY --from=ghcr.io/astral-sh/uv:0.8.0 /uv /usr/local/bin/uv

ENV PATH=/root/.pulumi/bin:$PATH \
    PULUMI_SKIP_UPDATE_CHECK=true \
    UV_LINK_MODE=copy
WORKDIR /app/deployment/gke
CMD ["bash"]
