.RECIPEPREFIX = >
CLUSTER ?= platform

help:
> @grep -E '^[a-z-]+:' $(MAKEFILE_LIST) | cut -d: -f1 | sed 's/^/  /'

kind-up:
> kind create cluster --name $(CLUSTER) --config bootstrap/kind-config.yaml
> kubectl apply -f https://kind.sigs.k8s.io/examples/ingress/deploy-ingress-nginx.yaml
> kubectl -n ingress-nginx wait --for=condition=Available deploy/ingress-nginx-controller --timeout=240s

bootstrap:
> bash bootstrap/install.sh

apps:
> kubectl apply -f platform/argocd/app-of-apps.yaml
> kubectl -n argocd get applications

health:
> kubectl -n platform port-forward svc/health-score 8080:80

smoke:
> pytest -q tests/smoke

clean:
> kind delete cluster --name $(CLUSTER)
