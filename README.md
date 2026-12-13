# Kubernetes Self-Service Application Platform

Golden-path platform for deploying containerized APIs: Backstage scaffolding →
Helm chart → Argo CD GitOps → Argo Rollouts canary → Gatekeeper admission →
Prometheus observability → Platform Health Score + autonomous drift remediation.

## Architecture

```
 Developer ──► Backstage golden path ──► Git PR (values.yaml + catalog-info)
                                             │
                                             ▼
                                    Argo CD (App-of-Apps)
                                             │  reconcile
                                             ▼
                     ┌───────────── Kubernetes cluster ─────────────┐
                     │  Gatekeeper  │  Rollouts canary  │  vCluster │
                     │  (admission) │  + AnalysisRun    │  tenants  │
                     └──────────────────────┬───────────────────────┘
                                            ▼
                        Prometheus ──► health-score API ──► Backstage scorecard
                                            ▲
                        drift-remediator ───┘  (OutOfSync → PR → auto-merge non-prod)
```

## Quickstart (local, kind)

```bash
make kind-up      # kind cluster + ingress
make bootstrap    # Argo CD + prints admin password
make apps         # registers app-of-apps → syncs everything
make health       # port-forward health-score to localhost:8080
make smoke        # pytest smoke suite
```

## Golden path

1. Backstage → "Create" → **API Service** template → fills `owner`, `repo`, `tier`.
2. Template opens a PR with `deploy/values.yaml`; merge triggers Argo CD sync.
3. Rollout progresses through canary steps gated by the `success-rate` AnalysisTemplate.
4. Score appears in Backstage within ~2 min; drift PRs open automatically.

## Repo layout

| Path | Purpose |
| --- | --- |
| `bootstrap/` | kind cluster + Argo CD install |
| `platform/argocd/` | App-of-Apps and child Applications |
| `platform/gatekeeper/` | ConstraintTemplates + constraints |
| `platform/monitoring/` | PrometheusRule alerts (drift, canary, error budget) |
| `charts/api-service/` | The reusable chart every team deploys |
| `services/health-score/` | DORA + cost + compliance → single score |
| `services/drift-remediator/` | OutOfSync → remediated PR → auto-merge |
| `backstage/` | Golden-path template + catalog entity |
| `tests/smoke/` | Python smoke tests |
