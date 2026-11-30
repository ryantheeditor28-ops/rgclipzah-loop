"""Store the trigger credentials as encrypted GitHub repo secrets.

Reads the cron-job.org API key from .secrets/ and the PAT from the live
cron-job.org job definition (or from .secrets/), then sets both as
repository secrets so the watchdog workflow can rebuild the job on its
own if cron-job.org ever disables it.

Nothing is printed except a redacted fingerprint.

Usage:
    python scripts_agency/store_trigger_secrets.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalize_trigger import cron_api, read_secret  # noqa: E402

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
TARGET_TITLE = "RGCIPZAH"


def set_secret(name: str, value: str) -> bool:
    result = subprocess.run(
        [GH, "secret", "set", name, "--repo", REPO, "--body", value],
        capture_output=True, text=True, timeout=180,
    )
    ok = result.returncode == 0
    print(f"  {name}: {'set' if ok else 'FAILED ' + result.stderr[:200]}")
    return ok


def pat_from_job(api_key: str) -> str:
    """The PAT stored inside the live cron-job.org job definition."""
    status, body = cron_api("GET", "/jobs", api_key)
    if status != 200:
        return ""
    for job in body.get("jobs", []):
        if job.get("title") != TARGET_TITLE:
            continue
        dstatus, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
        details = (dbody or {}).get("jobDetails") if isinstance(dbody, dict) else None
        if not details:
            continue
        headers = details.get("extendedData", {}).get("headers", {}) or {}
        return headers.get("Authorization", "").replace("Bearer ", "").strip()
    return ""


def main() -> int:
    api_key = read_secret("cronjob_api_key")
    pat = read_secret("github_trigger_token")
    if not pat and api_key:
        pat = pat_from_job(api_key)
        if pat:
            print(f"  recovered the PAT from the live job: {pat[:14]}...{pat[-4:]}")

    if not api_key:
        print("no cron-job.org API key - skipping")
    else:
        set_secret("CRONJOB_API_KEY", api_key)

    if not pat:
        print("no PAT - skipping TRIGGER_PAT")
    else:
        # GitHub reserves the GITHUB_ prefix for its own secrets.
        set_secret("TRIGGER_PAT", pat)

    print("\n=== repo secrets now ===")
    subprocess.run([GH, "secret", "list", "--repo", REPO],
                   capture_output=False, timeout=180)
    return 0


if __name__ == "__main__":
    sys.exit(main())
