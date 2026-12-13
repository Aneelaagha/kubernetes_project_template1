"""Autonomous GitOps drift remediation.

Watches Argo CD applications. When an app is OutOfSync beyond a grace period,
it writes the live manifest back to Git as a pull request. Non-prod apps are
auto-merged (self-healing); prod PRs require a human reviewer.
"""
import logging
import os
import time

import httpx
from github import Github

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("drift-remediator")

ARGOCD = os.getenv("ARGOCD_URL", "http://argocd-server.argocd.svc")
ARGOCD_TOKEN = os.environ["ARGOCD_TOKEN"]
GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
REPO = os.environ["GITHUB_REPO"]                      # OWNER/k8s-self-service-platform
BASE_BRANCH = os.getenv("BASE_BRANCH", "main")
GRACE_SECONDS = int(os.getenv("DRIFT_GRACE_SECONDS", "300"))
INTERVAL = int(os.getenv("POLL_INTERVAL_SECONDS", "60"))
AUTO_MERGE_ENVS = {"dev", "staging"}

_client = httpx.Client(
    base_url=ARGOCD, timeout=20, headers={"Authorization": f"Bearer {ARGOCD_TOKEN}"}
)


def out_of_sync_apps() -> list[dict]:
    resp = _client.get("/api/v1/applications")
    resp.raise_for_status()
    return [
        item
        for item in resp.json().get("items", [])
        if item.get("status", {}).get("sync", {}).get("status") == "OutOfSync"
    ]


def live_manifest(app_name: str) -> str:
    resp = _client.get(
        f"/api/v1/applications/{app_name}/manifests",
        params={"revision": "HEAD", "revisions": "HEAD"},
    )
    resp.raise_for_status()
    manifests = resp.json().get("manifests") or []
    return "---\n".join(manifests)


def environment_of(app: dict) -> str:
    for label in ("environment", "env"):
        if label in app["metadata"].get("labels", {}):
            return app["metadata"]["labels"][label]
    dest = app.get("spec", {}).get("destination", {}).get("namespace", "dev")
    return dest.split("-")[-1] if "-" in dest else "dev"


def remediate(app: dict, github_repo) -> None:
    name = app["metadata"]["name"]
    env = environment_of(app)
    path = f"platform/clusters/{env}/{name}/manifest.yaml"
    content = live_manifest(name)

    try:
        existing = github_repo.get_contents(path, ref=BASE_BRANCH)
        current = existing.decoded_content.decode()
    except Exception:
        existing, current = None, ""

    if current.strip() == content.strip():
        log.info("%s: live state already matches Git, skipping", name)
        return

    branch = f"drift/{name}-{int(time.time())}"
    github_repo.create_git_ref(ref=f"refs/heads/{branch}", sha=github_repo.get_branch(BASE_BRANCH).commit.sha)
    if existing:
        github_repo.update_file(path, f"fix(drift): reconcile {name}", content, existing.sha, branch=branch)
    else:
        github_repo.create_file(path, f"fix(drift): reconcile {name}", content, branch=branch)

    pr = github_repo.create_pull(
        title=f"fix(drift): reconcile {name} with live state",
        body=f"Automated drift remediation for **{name}** in `{env}`.\n\nLive state diverged from Git.",
        head=branch,
        base=BASE_BRANCH,
    )
    log.info("%s: opened PR #%s", name, pr.number)

    if env in AUTO_MERGE_ENVS:
        pr.merge(merge_method="squash")
        log.info("%s: auto-merged (non-prod, env=%s)", name, env)
    else:
        log.info("%s: PR requires human review (env=%s)", name, env)


def run_forever() -> None:
    github_repo = Github(GITHUB_TOKEN).get_repo(REPO)
    seen: dict[str, float] = {}
    while True:
        for app in out_of_sync_apps():
            name = app["metadata"]["name"]
            first_seen = seen.setdefault(name, time.time())
            if time.time() - first_seen < GRACE_SECONDS:
                continue
            try:
                remediate(app, github_repo)
                seen.pop(name, None)
            except Exception as exc:  # keep the loop alive
                log.error("%s: remediation failed: %s", name, exc)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    run_forever()
