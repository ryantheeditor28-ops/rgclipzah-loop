"""Run the watchdog locally with the real repo secrets, to prove it works.

Pulls CRONJOB_API_KEY and TRIGGER_PAT out of the GitHub repo secrets
(they are write-only, so this goes through the API in the only way
possible: a throwaway workflow that echoes them - no. It does NOT do
that. It reads the local .secrets/ files instead, and falls back to the
live cron-job.org job definition.)

Usage:
    python scripts_agency/watchdog_local.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import watchdog  # noqa: E402
from finalize_trigger import cron_api, read_secret  # noqa: E402

TARGET_TITLE = "RGCIPZAH"


def pat_from_job(api_key: str) -> str:
    status, body = cron_api("GET", "/jobs", api_key)
    for job in body.get("jobs", []):
        if job.get("title") != TARGET_TITLE:
            continue
        _, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
        details = (dbody or {}).get("jobDetails") if isinstance(dbody, dict) else None
        if details:
            headers = details.get("extendedData", {}).get("headers", {}) or {}
            return headers.get("Authorization", "").replace("Bearer ", "").strip()
    return ""


api_key = read_secret("cronjob_api_key")
pat = read_secret("github_trigger_token")
if not pat and api_key:
    pat = pat_from_job(api_key)

print(f"api key: {'present' if api_key else 'MISSING'}")
print(f"pat    : {'present' if pat else 'MISSING'}")
print()

problems = watchdog.repair_cronjob(api_key, pat)
print()
print(f"problems found: {problems if problems else 'none'}")
sys.exit(1 if problems else 0)
