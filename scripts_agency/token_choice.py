"""Compare the two candidate trigger tokens and pick the one that lasts.

The fine-grained PAT inside the cron job has a fixed expiry. The gh
CLI's OAuth token (gho_) is an OAuth token, which has no fixed expiry
unless the account enables OAuth app expiry.

This reports both, so the choice is made on facts rather than guesses.

Usage:
    python scripts_agency/token_choice.py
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
REPO = "rgclipzah-loop"
DISPATCH = f"https://api.github.com/repos/{USER}/{REPO}/actions/workflows/loop.yml/dispatches"

PRIVATE_REPOS = ["grand6-loop", "pixel-factory", "paxiul-shorts",
                 "openshorts-autopilot"]


def call(url: str, token: str, method: str = "GET",
         payload: dict | None = None) -> tuple[int, str, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), {}


def report(label: str, token: str) -> None:
    print(f"\n=== {label} ===")
    if not token:
        print("  not available")
        return
    print(f"  {token[:8]}...{token[-4:]} ({len(token)} chars)")

    status, body, headers = call("https://api.github.com/user", token)
    print(f"  /user -> HTTP {status}")
    for name, value in headers.items():
        if "scope" in name.lower():
            print(f"    {name}: {value}")

    print("  can it dispatch the loop?")
    status, _, _ = call(DISPATCH, token, method="POST", payload={"ref": "master"})
    print(f"    HTTP {status} {'(yes)' if status == 204 else '(no)'}")

    print("  which private repos can it see?")
    visible = []
    for repo in PRIVATE_REPOS:
        status, _, _ = call(f"https://api.github.com/repos/{USER}/{repo}", token)
        if status == 200:
            visible.append(repo)
    print(f"    {len(visible)}/{len(PRIVATE_REPOS)} private repos reachable"
          + (f": {', '.join(visible)}" if visible else ""))


def main() -> int:
    from finalize_trigger import cron_api, read_secret

    pat = read_secret("github_trigger_token")
    if not pat:
        api_key = read_secret("cronjob_api_key")
        if api_key:
            _, body = cron_api("GET", "/jobs", api_key)
            jobs = body.get("jobs", []) if isinstance(body, dict) else []
            for job in jobs:
                if job.get("title") != "RGCIPZAH":
                    continue
                _, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
                details = (dbody or {}).get("jobDetails") or {}
                headers = details.get("extendedData", {}).get("headers", {}) or {}
                pat = headers.get("Authorization", "").replace("Bearer ", "").strip()

    gho = subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                          timeout=120).stdout.strip()

    report("fine-grained PAT in the cron job", pat)
    report("gh CLI OAuth token (gho_)", gho)
    return 0


if __name__ == "__main__":
    sys.exit(main())
