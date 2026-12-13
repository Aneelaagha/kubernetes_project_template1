"""Smoke tests — run against a live platform (make smoke)."""
import os
import httpx
import pytest

BASE = os.getenv("PLATFORM_URL", "http://localhost:8080")


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=BASE, timeout=10) as c:
        yield c


def test_healthz(client):
    assert client.get("/healthz").status_code == 200


def test_score_is_actionable(client):
    body = client.get("/score").json()
    assert 0 <= body["score"] <= 100
    assert body["grade"] in {"A", "B", "C", "D"}
    assert all(0 <= v <= 100 for v in body["pillars"].values())


def test_metrics_exported(client):
    text = client.get("/metrics").text
    assert "platform_health_score" in text
