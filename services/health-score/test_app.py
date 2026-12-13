from fastapi.testclient import TestClient
import app as health


def test_healthz():
    assert TestClient(health.app).get("/healthz").json() == {"status": "ok"}


def test_score_shape(monkeypatch):
    monkeypatch.setattr(health, "prom_query", lambda expr: None)
    body = TestClient(health.app).get("/score").json()
    assert 0 <= body["score"] <= 100
    assert set(body["pillars"]) == {"delivery", "reliability", "cost", "compliance"}
    assert body["grade"] in {"A", "B", "C", "D"}


def test_scoring_bounds():
    assert health.score_reliability(0) == 1.0
    assert health.score_reliability(900) == 0.0
    assert health.score_compliance(0) == 1.0
    assert health.score_cost(0.65) == 1.0
