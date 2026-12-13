import json

import pytest

import remediator


def application(name="api", status="OutOfSync", namespace="team-dev", labels=None):
    return {
        "metadata": {"name": name, "labels": labels or {}},
        "spec": {"destination": {"namespace": namespace}},
        "status": {"sync": {"status": status}},
    }


class FakeArgoCD:
    def __init__(self, apps):
        self.apps = apps

    def applications(self):
        return self.apps

    def managed_resources(self, name):
        return [
            {
                "kind": "Secret",
                "namespace": "team-dev",
                "name": name,
                "targetState": json.dumps({"data": {"password": "git-value"}}),
                "liveState": json.dumps({"data": {"password": "live-value"}}),
            }
        ]


class FakeGitHub:
    def __init__(self):
        self.issues = {}

    def open_drift_titles(self):
        return set(self.issues)

    def open_issue(self, title, body):
        self.issues[title] = body
        return len(self.issues)


def make_watcher(apps):
    clock = [0.0]
    github = FakeGitHub()
    watcher = remediator.Watcher(FakeArgoCD(apps), github, 300, clock=lambda: clock[0])
    return watcher, github, clock


@pytest.mark.parametrize(
    "app, expected",
    [
        (application(namespace="team-dev"), "dev"),
        (application(labels={"environment": "prod"}), "prod"),
        (application(namespace="payments"), "prod"),  # unknown means careful
        (application(namespace="team-blue"), "prod"),
    ],
)
def test_environment_detection(app, expected):
    assert remediator.environment_of(app) == expected


def test_reports_once_after_grace_period():
    watcher, github, clock = make_watcher([application()])
    watcher.check_once()
    assert not github.issues

    clock[0] = 301
    watcher.check_once()
    watcher.check_once()
    assert list(github.issues) == ["Drift detected: api (dev)"]


def test_issue_never_contains_values():
    watcher, github, clock = make_watcher([application()])
    watcher.check_once()
    clock[0] = 301
    watcher.check_once()
    body = github.issues["Drift detected: api (dev)"]
    assert "data.password" in body
    assert "git-value" not in body and "live-value" not in body


def test_recovery_resets_the_grace_period():
    apps = [application()]
    watcher, github, clock = make_watcher(apps)
    watcher.check_once()
    apps[0]["status"]["sync"]["status"] = "Synced"
    watcher.check_once()
    apps[0]["status"]["sync"]["status"] = "OutOfSync"
    clock[0] = 301
    watcher.check_once()
    assert not github.issues


def test_suspicious_names_are_ignored():
    watcher, github, clock = make_watcher([application(name="../../secrets")])
    watcher.check_once()
    clock[0] = 301
    watcher.check_once()
    assert not github.issues


def test_settings_fail_clearly_when_secrets_are_missing():
    with pytest.raises(SystemExit, match="ARGOCD_TOKEN"):
        remediator.Settings.from_env({})
