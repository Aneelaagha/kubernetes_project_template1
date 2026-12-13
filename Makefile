.PHONY: help preview test kind-up images bootstrap apps health smoke clean
CLUSTER ?= platform
PORT ?= 8080
INGRESS_VERSION ?= controller-v1.15.1

help:
	@grep -E '^[a-z-]+:' $(MAKEFILE_LIST) | cut -d: -f1 | sed 's/^/  /'

preview:
	cd services/health-score && DEMO_MODE=true python3 -m uvicorn app:app --host 127.0.0.1 --port $(PORT) --no-server-header

test:
	cd services/health-score && python3 -m pytest -q
	cd services/drift-remediator && python3 -m pytest -q

kind-up:
	kind create cluster --name $(CLUSTER) --config bootstrap/kind-config.yaml
	kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/$(INGRESS_VERSION)/deploy/static/provider/kind/deploy.yaml
	kubectl -n ingress-nginx wait --for=condition=Available deploy/ingress-nginx-controller --timeout=240s

images:
	docker build -t ghcr.io/OWNER/health-score:2.0.0 services/health-score
	docker build -t ghcr.io/OWNER/drift-remediator:2.0.0 services/drift-remediator
	kind load docker-image ghcr.io/OWNER/health-score:2.0.0 ghcr.io/OWNER/drift-remediator:2.0.0 --name $(CLUSTER)

bootstrap:
	bash bootstrap/install.sh

apps:
	kubectl apply -f platform/argocd/projects.yaml -f platform/argocd/app-of-apps.yaml
	kubectl -n argocd get applications

health:
	@echo "Console: http://localhost:$(PORT)"
	kubectl -n platform port-forward svc/health-score $(PORT):80

smoke:
	python3 -m pytest -q tests/smoke

clean:
	kind delete cluster --name $(CLUSTER)
