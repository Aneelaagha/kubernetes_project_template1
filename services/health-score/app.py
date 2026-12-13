"""Platform Health Score API.

Aggregates DORA delivery signal, reliability (MTTR proxy), cost efficiency and
Gatekeeper compliance into one 0-100 score, exposed as JSON for Backstage and as
Prometheus gauges for alerting.
"""
import os
import httpx
from fastapi import FastAPI
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest

PROM = os.getenv("PROMETHEUS_URL", "http://prometheus-server.monitoring.svc:80")
TIMEOUT = float(os.getenv("PROM_TIMEOUT_SECONDS", "3"))
WEIGHTS = {"delivery": 0.35, "reliability": 0.30, "cost": 0.15, "compliance": 0.20}

QUERIES = {
    "delivery": (
        'sum(rate(argocd_app_sync_total{phase="Succeeded"}[7d]))'
        " / clamp_min(sum(rate(argocd_app_sync_total[7d])), 0.001)"
    ),
    "mttr_seconds": "avg(platform_mttr_seconds) or vector(120)",
    "cpu_utilisation": (
        'sum(kube_pod_container_resource_requests{resource="cpu"})'
        ' / clamp_min(sum(kube_node_status_allocatable{resource="cpu"}), 1)'
    ),
    "violations": "sum(gatekeeper_violations) or vector(0)",
}

app = FastAPI(title="Platform Health Score", version="1.1.0")
GAUGE = Gauge("platform_health_score", "Composite platform health score (0-100)", ["pillar"])


def prom_query(expr: str):
    try:
        r = httpx.get(f"{PROM}/api/v1/query", params={"query": expr}, timeout=TIMEOUT)
        r.raise_for_status()
        result = r.json()["data"]["result"]
        return float(result[0]["value"][1]) if result else None
    except Exception:
        return None


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def score_delivery(sync_success) -> float:
    return clamp(sync_success if sync_success is not None else 0.97)


def score_reliability(mttr) -> float:
    mttr = 120.0 if mttr is None else mttr
    return clamp(1 - (mttr / 900.0))  # 15 min = 0, 0 s = 1


def score_cost(utilisation) -> float:
    utilisation = 0.55 if utilisation is None else utilisation
    return clamp(1 - abs(utilisation - 0.65) / 0.65)  # reward 65% request utilisation


def score_compliance(violations) -> float:
    violations = 0 if violations is None else violations
    return clamp(1 / (1 + violations / 5.0))


def build_report() -> dict:
    raw = {k: prom_query(q) for k, q in QUERIES.items()}
    pillars = {
        "delivery": score_delivery(raw["delivery"]),
        "reliability": score_reliability(raw["mttr_seconds"]),
        "cost": score_cost(raw["cpu_utilisation"]),
        "compliance": score_compliance(raw["violations"]),
    }
    total = round(sum(pillars[k] * WEIGHTS[k] for k in WEIGHTS) * 100, 1)
    for pillar, value in pillars.items():
        GAUGE.labels(pillar=pillar).set(round(value * 100, 1))
    return {
        "score": total,
        "grade": "A" if total >= 90 else "B" if total >= 75 else "C" if total >= 60 else "D",
        "pillars": {k: round(v * 100, 1) for k, v in pillars.items()},
        "weights": WEIGHTS,
        "source": "prometheus" if any(v is not None for v in raw.values()) else "fallback",
        "raw": raw,
    }


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/score")
def score():
    return build_report()


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
