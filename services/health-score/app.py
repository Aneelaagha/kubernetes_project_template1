"""Platform Health Score: JSON API, Prometheus metrics and a small dashboard."""
from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest

import scoring

log = logging.getLogger("health-score")

PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://prometheus-server.monitoring.svc:80")
TIMEOUT_SECONDS = float(os.getenv("PROM_TIMEOUT_SECONDS", "3"))
# Caching keeps a busy dashboard (or a hostile client) from hammering Prometheus.
CACHE_SECONDS = float(os.getenv("CACHE_SECONDS", "15"))
# Sample numbers for trying the dashboard without a cluster. The UI labels them clearly.
DEMO_MODE = os.getenv("DEMO_MODE", "false").lower() == "true"
DEMO_MEASUREMENTS = {"delivery": 0.97, "reliability": 140.0, "cost": 0.48, "compliance": 1.0}

STATIC_DIR = Path(__file__).parent / "static"

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}

GAUGE = Gauge("platform_health_score", "Platform health score (0-100)", ["pillar"])

# The interactive API docs load scripts from a CDN and describe the service to
# anyone who can reach it, so they are switched off.
app = FastAPI(
    title="Platform Health Score",
    version="2.0.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_cache_lock = threading.Lock()
_cached: tuple[float, dict] | None = None


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    response.headers.setdefault("Cache-Control", "no-cache")
    return response


def query_prometheus(client: httpx.Client, expression: str) -> float | None:
    """Return the first value of an instant query, or None if there isn't one."""
    try:
        response = client.get("/api/v1/query", params={"query": expression})
        response.raise_for_status()
        result = response.json()["data"]["result"]
        return float(result[0]["value"][1]) if result else None
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
        log.warning("Prometheus query failed: %s", error)
        return None


def collect_measurements() -> dict[str, float | None]:
    with httpx.Client(base_url=PROMETHEUS_URL, timeout=TIMEOUT_SECONDS) as client:
        return {p.key: query_prometheus(client, p.query) for p in scoring.PILLARS}


def publish_metrics(report: dict) -> None:
    values = {**report["pillars"], "total": report["score"]}
    for pillar, value in values.items():
        if value is not None:
            GAUGE.labels(pillar=pillar).set(value)
            continue
        # Drop the series so alerts don't act on a stale number.
        try:
            GAUGE.remove(pillar)
        except KeyError:
            pass


def current_report() -> dict:
    global _cached
    with _cache_lock:
        if _cached and time.monotonic() - _cached[0] < CACHE_SECONDS:
            return _cached[1]

        if DEMO_MODE:
            report = scoring.build_report(DEMO_MEASUREMENTS)
            report["source"] = "demo"
        else:
            report = scoring.build_report(collect_measurements())
            publish_metrics(report)

        report["checked_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _cached = (time.monotonic(), report)
        return report


def reset_cache() -> None:
    global _cached
    with _cache_lock:
        _cached = None


@app.get("/")
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz")
async def healthz():  # async: answers even when worker threads are busy
    return {"status": "ok"}


@app.get("/score")
def score():
    return current_report()


@app.get("/metrics")
def metrics():
    current_report()  # so a scrape is meaningful even if nobody has opened the dashboard
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
