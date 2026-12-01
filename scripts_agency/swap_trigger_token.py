"""Swap the cron job's trigger credential to the non-expiring OAuth token.

Why this matters
----------------
The fine-grained PAT inside the cron job has a fixed expiry date. When
it dies, cron-job.org starts failing, the job gets auto-disabled after
25 failures, and the feed goes silent.

The gh CLI's `gho_` token is an OAuth token, not a PAT. OAuth tokens
issued by the GitHub CLI have no fixed expiry - GitHub only expires them
if the account explicitly opts into "Expiring OAuth apps", which is off
by default. So the same credential works indefinitely.

This script:
  1. proves the OAuth token can dispatch the workflow (live 204 check)
  2. writes it into the cron-job.org job definition
  3. stores it as the TRIGGER_PAT repo secret so the watchdog keeps the
     job in sync and can rebuild it from scratch if it is deleted

Usage:
    python scripts_agency/swap_trigger_token.py [--dry-run]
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

from finalize_trigger import cron_api, read_secret  # noqa: E402

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
TARGET_TITLE = "RGCIPZAH"
DISPATCH = f"https://api.github.com/repos/{REPO}/actions/workflows/loop.yml/dispatches"


def gh_token() -> str:
    return subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                          timeout=120).stdout.strip()


def dispatch_test(token: str) -> bool:
    req = urllib.request.Request(DISPATCH,
                                 data=json.dumps({"ref": "master"}).encode(),
                                 method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            print(f"  dispatch test: HTTP {resp.status}")
            return resp.status in (200, 204)
    except urllib.error.HTTPError as exc:
        print(f"  dispatch test FAILED: HTTP {exc.code} "
              f"{exc.read().decode('utf-8', 'replace')[:200]}")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"  dispatch test FAILED: {exc!r}")
        return False


def set_secret(name: str, value: str) -> bool:
    result = subprocess.run(
        [GH, "secret", "set", name, "--repo", REPO, "--body", value],
        capture_output=True, text=True, timeout=180,
    )
    ok = result.returncode == 0
    print(f"  repo secret {name}: {'set' if ok else 'FAILED ' + result.stderr[:200]}")
    return ok


def main() -> int:
    dry = "--dry-run" in sys.argv
    api_key = read_secret("cronjob_api_key")
    if not api_key:
        print("no cron-job.org API key - need .secrets/cronjob_api_key.txt")
        return 1

    token = gh_token()
    if not token:
        print("no gh token")
        return 1
    print(f"oauth token {token[:8]}...{token[-4:]} ({len(token)} chars)\n")

    print("=== 1. can it dispatch? ===")
    if not dispatch_test(token):
        print("refusing to swap in a token that cannot dispatch")
        return 1

    status, body = cron_api("GET", "/jobs", api_key)
    if status != 200:
        print(f"could not list jobs: HTTP {status} {body}")
        return 1
    jobs = body.get("jobs", []) if isinstance(body, dict) else []
    job = next((j for j in jobs if j.get("title") == TARGET_TITLE), None)
    if not job:
        print(f"no job titled {TARGET_TITLE!r}")
        return 1
    job_id = job["jobId"]

    _, dbody = cron_api("GET", f"/jobs/{job_id}", api_key)
    details = (dbody or {}).get("jobDetails") or {}
    current = (details.get("extendedData", {}).get("headers", {}) or {}).get(
        "Authorization", "")
    print(f"\n=== 2. job {job_id} ===")
    print(f"  current credential: {current[:20]}...")

    if current == f"Bearer {token}":
        print("  already using the OAuth token - nothing to swap")
    elif dry:
        print("  --dry-run: not writing")
    else:
        pstatus, pbody = cron_api(
            "PATCH", f"/jobs/{job_id}", api_key,
            {"job": {"extendedData": {
                "headers": {
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "Content-Type": "application/json",
                },
                "body": json.dumps({"ref": "master"}),
            }}},
        )
        print(f"  PATCH -> HTTP {pstatus}")
        if pstatus not in (200, 201):
            print(f"  {pbody}")
            return 1

        _, dbody = cron_api("GET", f"/jobs/{job_id}", api_key)
        details = (dbody or {}).get("jobDetails") or {}
        now = (details.get("extendedData", {}).get("headers", {}) or {}).get(
            "Authorization", "")
        print(f"  now: {now[:20]}...  swapped: {now == f'Bearer {token}'}")

    print("\n=== 3. repo secret (so the watchdog keeps it in sync) ===")
    if dry:
        print("  --dry-run: skipped")
    else:
        set_secret("TRIGGER_PAT", token)

    print("\ndone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
