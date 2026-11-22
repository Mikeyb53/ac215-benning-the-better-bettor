#!/usr/bin/env bash
# A shell in the deployment container with kubectl pointed at the cluster, for looking around and
# for the scaling demo. Usage (from cfb-predictor/): bash scripts/gke_shell.sh
#   kubectl get pods,hpa -n bettor          what's running and what the autoscalers see
#   kubectl get hpa -n bettor --watch       watch replicas change during the load test
#   kubectl logs -n bettor deploy/orchestrator -f
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gke_common.sh
build_deployer
deployer bash -c "gcloud container clusters get-credentials bettor-cluster --region '$REGION' --quiet \
  && kubectl config set-context --current --namespace=bettor > /dev/null && exec bash"
