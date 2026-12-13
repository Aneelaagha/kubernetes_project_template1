"""How the platform health score is worked out.

Everything here is plain arithmetic with no I/O, so it is easy to test and easy
to argue about. Change the thresholds here and the API and dashboard follow.

One rule matters more than the rest: if we don't have a measurement, we say so.
We never substitute an optimistic default, because a green score during a
monitoring outage is worse than no score at all.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

# Time to recover that earns a reliability score of zero.
WORST_MTTR_SECONDS = 15 * 60
# CPU requests as a share of allocatable. Lower wastes money, higher leaves no headroom.
TARGET_CPU_UTILISATION = 0.65
# Number of policy violations that halves the compliance score.
VIOLATIONS_HALF_LIFE = 5


def clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def score_delivery(sync_success_ratio: float) -> float:
    return clamp(sync_success_ratio)


def score_reliability(mttr_seconds: float) -> float:
    return clamp(1 - mttr_seconds / WORST_MTTR_SECONDS)


def score_cost(cpu_utilisation: float) -> float:
    distance = abs(cpu_utilisation - TARGET_CPU_UTILISATION)
    return clamp(1 - distance / TARGET_CPU_UTILISATION)


def score_compliance(violations: float) -> float:
    return clamp(1 / (1 + violations / VIOLATIONS_HALF_LIFE))


@dataclass(frozen=True)
class Pillar:
    key: str
    label: str
    weight: float
    query: str
    score: Callable[[float], float]
    question: str
    describe: Callable[[float], str]
    advice: str


PILLARS = (
    Pillar(
        key="delivery",
        label="Delivery",
        weight=0.35,
        # The "> 0" filter gives "no data" for a quiet week instead of a 0% success rate.
        query=(
            'sum(increase(argocd_app_sync_total{phase="Succeeded"}[7d]))'
            " / (sum(increase(argocd_app_sync_total[7d])) > 0)"
        ),
        score=score_delivery,
        question="Are deployments landing cleanly?",
        describe=lambda v: f"{v:.0%} of syncs succeeded over the last 7 days.",
        advice="Check the failed syncs in Argo CD; they usually share a cause.",
    ),
    Pillar(
        key="reliability",
        label="Reliability",
        weight=0.30,
        query="avg(platform_mttr_seconds)",
        score=score_reliability,
        question="How quickly do we recover?",
        describe=lambda v: f"Recovery takes about {v / 60:.1f} minutes on average.",
        advice="Abort bad canaries early and keep the rollback runbook close.",
    ),
    Pillar(
        key="cost",
        label="Cost efficiency",
        weight=0.15,
        query=(
            'sum(kube_pod_container_resource_requests{resource="cpu"})'
            ' / sum(kube_node_status_allocatable{resource="cpu"})'
        ),
        score=score_cost,
        question="Are we paying for capacity we use?",
        describe=lambda v: (
            f"{v:.0%} of CPU is requested (the sweet spot is about {TARGET_CPU_UTILISATION:.0%})."
        ),
        advice="Compare CPU requests with real usage and adjust the largest services first.",
    ),
    Pillar(
        key="compliance",
        label="Policy compliance",
        weight=0.20,
        query="sum(gatekeeper_violations)",
        score=score_compliance,
        question="Are workloads following the rules?",
        describe=lambda v: (
            "No policy violations right now."
            if v == 0
            else f"{v:.0f} policy violation{'s' if v != 1 else ''} to clean up."
        ),
        advice="See which workloads are flagged with: kubectl get constraints -o yaml",
    ),
)

WEIGHTS = {p.key: p.weight for p in PILLARS}


def grade_for(score: float) -> str:
    if score >= 90:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    return "D"


def status_for(score: float | None) -> str:
    if score is None:
        return "unknown"
    if score >= 90:
        return "good"
    if score >= 75:
        return "watch"
    return "act"


def headline_for(score: float | None, details: dict) -> str:
    if score is None:
        return "We can't reach the metrics yet, so there is no score to show."

    measured = {k: d for k, d in details.items() if d["score"] is not None}
    weakest = min(measured.values(), key=lambda d: d["score"])
    missing = len(details) - len(measured)
    caveat = f" {missing} of {len(details)} signals are missing." if missing else ""

    if weakest["status"] == "good":
        return f"Things look healthy.{caveat}"
    if weakest["status"] == "watch":
        return f"Mostly fine. Keep an eye on {weakest['label'].lower()}.{caveat}"
    return f"{weakest['label']} needs attention.{caveat}"


def build_report(measurements: dict[str, float | None]) -> dict:
    """Turn raw measurements (``None`` or NaN means unavailable) into a report."""
    details = {}
    for pillar in PILLARS:
        value = measurements.get(pillar.key)
        if value is not None and not math.isfinite(value):
            value = None
        score = None if value is None else round(pillar.score(value) * 100, 1)
        details[pillar.key] = {
            "label": pillar.label,
            "question": pillar.question,
            "weight": pillar.weight,
            "score": score,
            "status": status_for(score),
            "explanation": "No data from Prometheus." if value is None else pillar.describe(value),
            "next_step": pillar.advice if status_for(score) in ("watch", "act") else None,
        }

    # Missing pillars are left out and the remaining weights re-balanced.
    measured = [(d["score"], d["weight"]) for d in details.values() if d["score"] is not None]
    total = None
    if measured:
        total = round(sum(s * w for s, w in measured) / sum(w for _, w in measured), 1)

    if not measured:
        source = "unavailable"
    elif len(measured) < len(PILLARS):
        source = "partial"
    else:
        source = "prometheus"

    return {
        "score": total,
        "grade": None if total is None else grade_for(total),
        "headline": headline_for(total, details),
        "source": source,
        "pillars": {k: d["score"] for k, d in details.items()},
        "details": details,
        "weights": WEIGHTS,
    }
