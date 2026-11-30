"""Harden every cron-job.org job: failure emails on, and a clean UTC grid.

Uses the cron-job.org API key to PATCH each job's notification settings
so the account gets an email the moment a job starts failing (a dead PAT,
a wrong URL, a GitHub outage). cron-job.org silently disables a job after
25 consecutive failures, so without this the feed would just go quiet.

Also normalises the RGCIPZAH job's schedule to UTC.

Usage:
    python scripts_agency/cronjob_harden.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalize_trigger import cron_api, read_secret  # noqa: E402

TARGET_TITLE = "RGCIPZAH"

NOTIFICATION = {
    # email us after 3 failures in a row
    "onFailure": True,
    "onFailureCount": 3,
    # and again when it starts working again
    "onSuccess": True,
    # and if cron-job.org auto-disables it
    "onDisable": True,
    "onSslCertExpiry": False,
    "mode": 1,          # all notification channels (the account email)
    "selectedChannels": [],
}

# every hour, minute 0, UTC. The workflow's due-gate turns that into
# one post every 2 hours with an exact 2h gap.
UTC_HOURLY = {
    "timezone": "UTC",
    "expiresAt": 0,
    "hours": [-1],
    "minutes": [0],
    "mdays": [-1],
    "months": [-1],
    "wdays": [-1],
}


def main() -> int:
    api_key = read_secret("cronjob_api_key")
    if not api_key:
        print("no api key in .secrets/cronjob_api_key.txt")
        return 1

    status, body = cron_api("GET", "/jobs", api_key)
    if status != 200:
        print(f"could not list jobs: HTTP {status} {body}")
        return 1
    jobs = body.get("jobs", [])

    for job in jobs:
        job_id = job["jobId"]
        title = job.get("title", "")
        patch: dict = {"job": {"notification": NOTIFICATION}}

        if title == TARGET_TITLE:
            patch["job"]["schedule"] = UTC_HOURLY

        pstatus, pbody = cron_api("PATCH", f"/jobs/{job_id}", api_key, patch)
        print(f"job {job_id} {title!r}: PATCH -> HTTP {pstatus}")
        if pstatus not in (200, 201):
            print(f"  {pbody}")

    print("\n=== verify ===")
    status, body = cron_api("GET", "/jobs", api_key)
    for job in body.get("jobs", []):
        dstatus, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
        details = (dbody or {}).get("jobDetails") if isinstance(dbody, dict) else None
        if not details:
            continue
        notif = details.get("notification", {})
        sched = details.get("schedule", {})
        print(f"job {job['jobId']} {job.get('title')!r}")
        print(f"   enabled={details.get('enabled')} "
              f"onFailure={notif.get('onFailure')} "
              f"x{notif.get('onFailureCount')} "
              f"onSuccess={notif.get('onSuccess')} "
              f"onDisable={notif.get('onDisable')}")
        print(f"   schedule={sched.get('timezone')} "
              f"hours={sched.get('hours')} minutes={sched.get('minutes')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
