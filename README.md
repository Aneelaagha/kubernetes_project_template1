# Kubernetes Self-Service Platform

A paved road for shipping containerised APIs. A team fills in one short form, opens
a pull request, and gets canary releases, probes, autoscaling, a locked-down network
policy and a health score, without writing Kubernetes YAML from scratch.

```
Backstage template or Platform Console ─► pull request (apps/<name>/values.yaml)
                                                │ merge
                                                ▼
                                   Argo CD (ApplicationSet) ─► Helm chart
                                                │
              Gatekeeper checks it ─► Argo Rollouts canary ─► running service
                                                │
        Prometheus ─► Platform Console (health score) · drift remediator ─► GitHub issue
```

## Try the console without a cluster

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r services/health-score/requirements.txt
make preview          # http://localhost:8080, with clearly labelled sample data
# port already taken? use: make preview PORT=8090
```

## Run the platform locally

You need Docker, kind, kubectl and about 8 GB of free memory.

1. Replace the `OWNER` placeholder with your GitHub user or organisation **in lowercase**, then push
   (Argo CD deploys from GitHub, not from your laptop):
   ```bash
   grep -rl OWNER platform backstage charts Makefile docs | xargs sed -i.bak 's/OWNER/your-org/g'
   find . -name '*.bak' -delete
   ```
2. Create the cluster and install Argo CD:
   ```bash
   make kind-up bootstrap images apps
   ```
3. Give the drift remediator its credentials (see below).
4. Open the console with `make health`, then run `make smoke` in another terminal.

### Drift remediator credentials

| Key | What it is |
| --- | --- |
| `argocd-token` | `argocd account generate-token --account drift-remediator` (read-only account created by `bootstrap`) |
| `github-token` | Fine-grained token for this repository only, with **Issues: read and write** |
| `argocd-ca` | Argo CD's certificate, so TLS is verified |

```bash
umask 077 && mkdir -p ~/.platform-secrets && cd ~/.platform-secrets
argocd account generate-token --account drift-remediator > argocd-token
# paste the GitHub token into a file called github-token using your editor
kubectl -n argocd get secret argocd-secret -o jsonpath='{.data.tls\.crt}' | base64 -d > argocd-ca
kubectl -n platform create secret generic drift-remediator \
  --from-file=argocd-token --from-file=github-token --from-file=argocd-ca
```

## Ship a service

Use the Backstage **API Service** template, or the console's **Ship a service** form.
Either way you end up with `apps/<name>/values.yaml`. Merge it and Argo CD deploys to
the `<name>-<environment>` namespace. Your service needs to:

- listen on the port you chose and answer `GET /healthz`
- run as a non-root user with a read-only filesystem (`/tmp` is writable)
- expose `http_requests_total` on `/metrics`, which the canary analysis reads
- list any outbound connections under `networkPolicy.extraEgress`

## Security model

- Workloads run non-root, with no Linux capabilities and no Kubernetes API token.
- Gatekeeper rejects privileged containers, host namespaces, `hostPath`, unpinned
  images and missing limits or probes, including on bare Pods and init containers.
- Services deploy through a restricted Argo CD project that can only create
  namespaced resources in `*-dev`, `*-staging` and `*-prod`.
- The drift remediator only reads from Argo CD and only writes GitHub issues. It never
  copies cluster state or secret values into Git.
- **The console has no login.** It is read-only, but keep it behind a port-forward or
  an authenticating proxy. Do not put it on a public ingress as it is.

## Before you call it production

These are not set up by this repository yet:

- **Prometheus.** Install `kube-prometheus-stack` or similar, check the address in
  `PROMETHEUS_URL` and the chart's AnalysisTemplate, then apply `platform/monitoring/`.
  Without it the console shows "no data" and canaries fail their analysis.
- **MTTR.** `platform_mttr_seconds` has to be published by your incident tooling.
- **Image publishing.** CI builds the images but does not push or sign them.
- **Branch protection** on `main`, since merging is what deploys.
- **Single sign-on** for Argo CD and the console.

## Repository layout

| Path | Purpose |
| --- | --- |
| `apps/` | One folder per deployed service |
| `charts/api-service/` | The chart every service uses |
| `services/health-score/` | Scoring API and the Platform Console |
| `services/drift-remediator/` | Turns drift into GitHub issues |
| `platform/` | Argo CD, Gatekeeper, monitoring and service manifests |
| `backstage/` | Golden-path template and catalog entry |
| `bootstrap/` | Local cluster and Argo CD install |
| `docs/runbooks/` | What to do when things break |

Run all unit tests with `make test` after installing each service's `requirements-dev.txt`.
