#!/usr/bin/env bash
# Spin up a local Zero to JupyterHub on kind, with metrics-server, ready for the dashboard.
#
#   dev/up.sh            # create cluster + install Z2JH
#   dev/up.sh dashboard  # also build the dashboard image and install its chart
#
# Then open http://localhost:8080 (log in as "admin", password "dev") and go to
# Services -> dashboard, or http://localhost:8080/services/dashboard/.
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=jhdash
NAMESPACE=jhub
Z2JH_VERSION=${Z2JH_VERSION:-4.4.5}

if ! kind get clusters | grep -qx "$CLUSTER"; then
  kind create cluster --config dev/kind-config.yaml --wait 180s
fi

helm upgrade --install metrics-server metrics-server \
  --repo https://kubernetes-sigs.github.io/metrics-server/ \
  --namespace kube-system --set 'args={--kubelet-insecure-tls}' --wait

helm upgrade --install jhub jupyterhub \
  --repo https://hub.jupyter.org/helm-chart/ --version "$Z2JH_VERSION" \
  --namespace "$NAMESPACE" --create-namespace \
  --values dev/z2jh-values.yaml --timeout 15m --wait

if [[ "${1:-}" == "dashboard" ]]; then
  docker build -t jupyterhub-k8s-dashboard:dev .
  kind load docker-image jupyterhub-k8s-dashboard:dev --name "$CLUSTER"
  helm upgrade --install jupyterhub-dashboard charts/jupyterhub-dashboard \
    --namespace "$NAMESPACE" \
    --values dev/dashboard-values.yaml --wait
  kubectl -n "$NAMESPACE" rollout restart deploy/jupyterhub-dashboard
  kubectl -n "$NAMESPACE" rollout status deploy/jupyterhub-dashboard
fi

kubectl -n "$NAMESPACE" get pods -o wide
echo
echo "JupyterHub: http://localhost:8080  (admin / dev)"
echo "Dashboard:  http://localhost:8080/services/dashboard/"
