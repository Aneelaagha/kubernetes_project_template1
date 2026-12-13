#!/usr/bin/env bash
# Installs Argo CD and creates a read-only account for the drift remediator.
set -euo pipefail
ARGOCD_VERSION="${ARGOCD_VERSION:-v3.6.6}"

kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
# Server-side apply: some Argo CD CRDs are too large for client-side apply.
kubectl apply --server-side --force-conflicts -n argocd \
  -f "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml"
kubectl -n argocd wait --for=condition=Available deploy --all --timeout=300s

# The remediator may list and inspect applications, and nothing else.
kubectl -n argocd patch configmap argocd-cm --type merge \
  -p '{"data":{"accounts.drift-remediator":"apiKey"}}'
kubectl -n argocd patch configmap argocd-rbac-cm --type merge \
  -p '{"data":{"policy.csv":"p, drift-remediator, applications, get, */*, allow\n"}}'

cat <<'NEXT'
──────────────────────────────────────────────
Argo CD is ready.

Admin password (change it after first login, then delete the secret):
  kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d

Open the UI:  kubectl -n argocd port-forward svc/argocd-server 8443:443
Next:         make apps
NEXT
