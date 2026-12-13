import pytest
from fastapi.testclient import TestClient

import app as health
import scoring

HEALTHY = {"delivery": 1.0, "reliability": 0.0, "cost": 0.65, "compliance": 0.0}


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    monkeypatch.setattr(health, "DEMO_MODE", False)
    health.reset_cache()


@pytest.fixture
def client():
    return TestClient(health.app)


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_perfect_measurements_score_100():
    report = scoring.build_report(HEALTHY)
    assert (report["score"], report["grade"], report["source"]) == (100.0, "A", "prometheus")


def test_no_data_means_no_score(client, monkeypatch):
    monkeypatch.setattr(health, "collect_measurements", lambda: {})
    body = client.get("/score").json()
    assert body["score"] is None
    assert body["grade"] is None
    assert body["source"] == "unavailable"


def test_missing_and_nan_signals_are_not_guessed():
    report = scoring.build_report({**HEALTHY, "cost": float("nan"), "delivery": None})
    assert report["pillars"]["cost"] is None
    assert report["pillars"]["delivery"] is None
    assert report["source"] == "partial"
    assert "2 of 4 signals are missing" in report["headline"]


def test_headline_names_the_weakest_area():
    report = scoring.build_report({**HEALTHY, "compliance": 20.0})
    assert report["headline"].startswith("Policy compliance needs attention")


def test_scoring_bounds():
    assert scoring.score_reliability(0) == 1.0
    assert scoring.score_reliability(10_000) == 0.0
    assert scoring.score_compliance(0) == 1.0
    assert scoring.score_cost(0.65) == 1.0


def test_results_are_cached(client, monkeypatch):
    calls = []
    monkeypatch.setattr(health, "collect_measurements", lambda: calls.append(1) or HEALTHY)
    client.get("/score")
    client.get("/score")
    client.get("/metrics")
    assert len(calls) == 1


def test_metrics_report_total(client, monkeypatch):
    monkeypatch.setattr(health, "collect_measurements", lambda: HEALTHY)
    assert 'platform_health_score{pillar="total"} 100.0' in client.get("/metrics").text


def test_dashboard_is_served_with_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_api_docs_are_disabled(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
