"""Show the cron-job.org execution history for one job, newest first.

Usage:
    python scripts_agency/cronjob_history.py [title]
"""
from __future__ import annotations

import datetime
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalize_trigger import cron_api, read_secret  # noqa: E402

TARGET = sys.argv[1] if len(sys.argv) > 1 else "RGCIPZAH"

api_key = read_secret("cronjob_api_key")
status, body = cron_api("GET", "/jobs", api_key)
jobs = body.get("jobs", []) if isinstance(body, dict) else []
job = next((j for j in jobs if j.get("title") == TARGET), None)
if not job:
    print(f"no job titled {TARGET!r}")
    raise SystemExit(1)

print(f"job {job['jobId']} {TARGET!r}  enabled={job.get('enabled')}  "
      f"schedule={job.get('schedule')}")

hstatus, hbody = cron_api("GET", f"/jobs/{job['jobId']}/history", api_key)
print(f"history HTTP {hstatus}\n")
if isinstance(hbody, dict):
    for item in reversed(hbody.get("history", [])[-12:]):
        when = datetime.datetime.fromtimestamp(item.get("date", 0),
                                               datetime.timezone.utc)
        print(f"  {when:%Y-%m-%d %H:%M} UTC  status={item.get('status')} "
              f"http={item.get('httpStatus')} {item.get('statusText')}")
    print("\nnext predicted:")
    for ts in hbody.get("predictions", []) or []:
        when = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
        print(f"  {when:%Y-%m-%d %H:%M} UTC")
