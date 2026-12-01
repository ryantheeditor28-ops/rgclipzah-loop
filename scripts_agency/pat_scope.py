"""How broad is the PAT inside the cron job?

Checks which repos the PAT can see (is it scoped to one repo or all of
them?) and whether it can create repos (a repo-scoped PAT cannot).

The PAT is read out of the live cron-job.org job definition, so it needs
the cron-job.org API key. The API key is read from .secrets/ - if it is
not there, fetch it from the repo secret of the same name.

Usage:
    python scripts_agency/pat_scope.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

GH = r"C:\Program Files\GitHub CLI\gh.exe"
USER = "ryantheeditor28-ops"

REPOS = [
    "rgclipzah-loop",
    "grand6-loop",
    "pixel-factory",
    "openshorts-autopilot",
    "paxiul-shorts",
]


def call(url: str, token: str, method: str = "GET",
         payload: dict | None = None) -> tuple[int, str, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), {}


def main() -> int:
    from finalize_trigger import cron_api, read_secret

    api_key = read_secret("cronjob_api_key")
    pat = read_secret("github_trigger_token")
    if not pat and api_key:
        _, body = cron_api("GET", "/jobs", api_key)
        for job in body.get("jobs", []):
            if job.get("title") != "RGCIPZAH":
                continue
            _, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
            details = (dbody or {}).get("jobDetails") or {}
            headers = details.get("extendedData", {}).get("headers", {}) or {}
            pat = headers.get("Authorization", "").replace("Bearer ", "").strip()
    if not pat:
        print("no PAT found - need .secrets/cronjob_api_key.txt")
        return 1
    print(f"PAT {pat[:14]}...{pat[-4:]}\n")

    print("=== which repos can it see? ===")
    for repo in REPOS:
        status, body, _ = call(f"https://api.github.com/repos/{USER}/{repo}", pat)
        if status == 200:
            perms = json.loads(body).get("permissions", {})
            print(f"  {repo:24s} HTTP 200  {json.dumps(perms)}")
        else:
            print(f"  {repo:24s} HTTP {status}")

    print("\n=== can it create a repo? (a repo-scoped PAT cannot) ===")
    status, body, _ = call("https://api.github.com/user/repos", pat, method="POST",
                           payload={"name": "rgclipzah-scope-probe",
                                    "private": True, "auto_init": False})
    print(f"  POST /user/repos -> HTTP {status}")
    if status == 201:
        try:
            created = json.loads(body)
            print(f"    created {created.get('full_name')} - deleting it")
            subprocess.run([GH, "repo", "delete", created.get("full_name"), "--yes"],
                           capture_output=True, text=True, timeout=180)
        except json.JSONDecodeError:
            print("   ", body[:200])
    else:
        print("   ", body[:200].replace("\n", " "))
    return 0


if __name__ == "__main__":
    sys.exit(main())
