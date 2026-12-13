#!/usr/bin/env bash
set -euo pipefail
ARGOCD_VERSION="${ARGOCD_VERSION:-v2.11.3}"

kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n argocd -f "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml"
kubectl -n argocd wait --for=condition=Available deploy --all --timeout=300s

echo "──────────────────────────────────────────────"
echo "Argo CD admin password:"
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath='{.data.password}' | base64 -d; echo
echo "Port-forward: kubectl -n argocd port-forward svc/argocd-server 8443:443"
echo "Next: make apps"
