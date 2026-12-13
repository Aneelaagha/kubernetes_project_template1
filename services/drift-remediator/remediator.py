"""Tell people when the cluster has drifted from Git.

When an Argo CD application stays OutOfSync for longer than a grace period, this
service opens a GitHub issue saying which resources and fields differ.

It deliberately does not copy live cluster state back into Git. Doing that would
let anyone with cluster access push changes past code review, and could commit
secrets to the repository. For the same reason the issue lists field *names*
only, never their values.
"""
from __future__ import annotations

import json
import logging
import os
import re
import signal
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

log = logging.getLogger("drift-remediator")

DRIFT_LABEL = "drift"
MAX_FIELDS_PER_RESOURCE = 20
# Kubernetes object names. Anything else never reaches a URL or an issue title.
VALID_NAME = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")


@dataclass(frozen=True)
class Settings:
    argocd_url: str
    argocd_token: str
    github_token: str
    github_repo: str
    argocd_ca_file: str | None = None
    github_api_url: str = "https://api.github.com"
    grace_seconds: int = 300
    poll_seconds: int = 60
    health_port: int = 8080

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        required = ("ARGOCD_TOKEN", "GITHUB_TOKEN", "GITHUB_REPO")
        missing = [name for name in required if not env.get(name)]
        if missing:
            raise SystemExit(f"Missing required environment variables: {', '.join(missing)}")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", env["GITHUB_REPO"]):
            raise SystemExit("GITHUB_REPO must look like owner/repository")
        return cls(
            argocd_url=env.get("ARGOCD_URL", "https://argocd-server.argocd.svc"),
            argocd_token=env["ARGOCD_TOKEN"].strip(),
            github_token=env["GITHUB_TOKEN"].strip(),
            github_repo=env["GITHUB_REPO"],
            argocd_ca_file=env.get("ARGOCD_CA_FILE") or None,
            grace_seconds=int(env.get("DRIFT_GRACE_SECONDS", "300")),
            poll_seconds=int(env.get("POLL_INTERVAL_SECONDS", "60")),
        )


def environment_of(app: dict) -> str:
    """Work out an app's environment. Unknown is treated as prod, the careful choice."""
    labels = app.get("metadata", {}).get("labels") or {}
    namespace = app.get("spec", {}).get("destination", {}).get("namespace", "")
    for candidate in (labels.get("environment"), labels.get("env"), namespace.rsplit("-", 1)[-1]):
        if candidate in ("dev", "staging", "prod"):
            return candidate
    return "prod"


def changed_fields(wanted, live, path: str = "") -> list[str]:
    """Paths at which two parsed manifests differ. Values are never returned."""
    if isinstance(wanted, dict) and isinstance(live, dict):
        found = []
        for key in sorted(set(wanted) | set(live)):
            child = f"{path}.{key}" if path else str(key)
            if key in wanted and key in live:
                found += changed_fields(wanted[key], live[key], child)
            else:
                found.append(child)
        return found
    if isinstance(wanted, list) and isinstance(live, list) and len(wanted) == len(live):
        return [
            field
            for index, (a, b) in enumerate(zip(wanted, live))
            for field in changed_fields(a, b, f"{path}[{index}]")
        ]
    return [] if wanted == live else [path or "(whole resource)"]


def drifted_resources(items: list[dict]) -> list[tuple[str, list[str]]]:
    """Summarise Argo CD's managed-resources response."""
    drifted = []
    for item in items:
        wanted = json.loads(item.get("predictedLiveState") or item.get("targetState") or "null")
        live = json.loads(item.get("normalizedLiveState") or item.get("liveState") or "null")
        if wanted == live:
            continue
        where = "/".join(filter(None, (item.get("namespace"), item.get("name"))))
        title = f"{item.get('kind', 'Resource')} {where}"
        if wanted is None:
            fields = ["exists in the cluster but not in Git"]
        elif live is None:
            fields = ["defined in Git but missing from the cluster"]
        else:
            fields = changed_fields(wanted, live)
        drifted.append((title, fields))
    return drifted


def inline_code(text: str) -> str:
    # Backticks stop @mentions and Markdown in field names from being rendered.
    return "`" + text.replace("`", "'").replace("\n", " ")[:200] + "`"


def issue_body(name: str, env: str, resources: list[tuple[str, list[str]]]) -> str:
    lines = [f"**{name}** ({env}) no longer matches Git.", "", "### What differs", ""]
    for title, fields in resources:
        lines.append(f"- {inline_code(title)}")
        lines += [f"  - {inline_code(f)}" for f in fields[:MAX_FIELDS_PER_RESOURCE]]
        if len(fields) > MAX_FIELDS_PER_RESOURCE:
            lines.append(f"  - and {len(fields) - MAX_FIELDS_PER_RESOURCE} more")
    lines += [
        "",
        "### What to do",
        "",
        f"1. Look at the values: `argocd app diff {name}`",
        f"2. Unwanted change? Restore Git's version: `argocd app sync {name}`",
        "3. Wanted change? Make it in Git through a pull request.",
        "",
        "See `docs/runbooks/drift.md`. Values are left out of this issue on purpose.",
    ]
    return "\n".join(lines)


class ArgoCD:
    def __init__(self, settings: Settings):
        self.client = httpx.Client(
            base_url=settings.argocd_url,
            timeout=20,
            headers={"Authorization": f"Bearer {settings.argocd_token}"},
            verify=settings.argocd_ca_file or True,
        )

    def applications(self) -> list[dict]:
        response = self.client.get("/api/v1/applications")
        response.raise_for_status()
        return response.json().get("items") or []

    def managed_resources(self, name: str) -> list[dict]:
        response = self.client.get(f"/api/v1/applications/{name}/managed-resources")
        response.raise_for_status()
        return response.json().get("items") or []


class GitHub:
    """Needs a token with Issues read/write on one repository, and nothing else."""

    def __init__(self, settings: Settings):
        self.issues_path = f"/repos/{settings.github_repo}/issues"
        self.client = httpx.Client(
            base_url=settings.github_api_url,
            timeout=20,
            headers={
                "Authorization": f"Bearer {settings.github_token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "drift-remediator",
            },
        )

    def open_drift_titles(self) -> set[str]:
        titles, page = set(), 1
        while True:
            response = self.client.get(
                self.issues_path,
                params={"state": "open", "labels": DRIFT_LABEL, "per_page": 100, "page": page},
            )
            response.raise_for_status()
            batch = response.json()
            titles.update(issue["title"] for issue in batch)
            if len(batch) < 100:
                return titles
            page += 1

    def open_issue(self, title: str, body: str) -> int:
        response = self.client.post(
            self.issues_path, json={"title": title, "body": body, "labels": [DRIFT_LABEL]}
        )
        response.raise_for_status()
        return response.json()["number"]


class Watcher:
    def __init__(self, argocd, github, grace_seconds: int, clock=time.monotonic):
        self.argocd = argocd
        self.github = github
        self.grace_seconds = grace_seconds
        self.clock = clock
        self.first_seen: dict[str, float] = {}

    def check_once(self) -> None:
        out_of_sync = {}
        for app in self.argocd.applications():
            name = app.get("metadata", {}).get("name", "")
            status = app.get("status", {}).get("sync", {}).get("status")
            if status == "OutOfSync" and VALID_NAME.match(name):
                out_of_sync[name] = app

        # An app that recovered starts a fresh grace period next time.
        self.first_seen = {n: t for n, t in self.first_seen.items() if n in out_of_sync}

        now = self.clock()
        overdue = [
            name
            for name in out_of_sync
            if now - self.first_seen.setdefault(name, now) >= self.grace_seconds
        ]
        if not overdue:
            return

        already_reported = self.github.open_drift_titles()
        for name in overdue:
            env = environment_of(out_of_sync[name])
            title = f"Drift detected: {name} ({env})"
            if title in already_reported:
                continue
            try:
                resources = drifted_resources(self.argocd.managed_resources(name))
                if resources:
                    number = self.github.open_issue(title, issue_body(name, env, resources))
                    log.info("%s: opened issue #%s", name, number)
            except (httpx.HTTPError, ValueError) as error:
                log.error("%s: could not report drift: %s", name, error)


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/healthz" else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass  # probe traffic is just noise


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()

    server = ThreadingHTTPServer(("0.0.0.0", settings.health_port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    watcher = Watcher(ArgoCD(settings), GitHub(settings), settings.grace_seconds)
    log.info("Watching for drift every %ss", settings.poll_seconds)
    while not stop.is_set():
        try:
            watcher.check_once()
        except Exception:  # an outage upstream must not stop the loop
            log.exception("Drift check failed, will retry")
        stop.wait(settings.poll_seconds)
    server.shutdown()


if __name__ == "__main__":
    main()
