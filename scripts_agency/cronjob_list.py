"""List every cron-job.org job in the account, with its details."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalize_trigger import cron_api, read_secret  # noqa: E402

api_key = read_secret("cronjob_api_key")
if not api_key:
    print("no api key")
    raise SystemExit(1)

status, body = cron_api("GET", "/jobs", api_key)
print(f"GET /jobs -> HTTP {status}")
if status != 200:
    print(body)
    raise SystemExit(1)

jobs = body.get("jobs", [])
print(f"{len(jobs)} job(s)\n")
for job in jobs:
    print(f"--- jobId {job.get('jobId')}  {job.get('title')!r}")
    print(f"    enabled   : {job.get('enabled')}")
    print(f"    url       : {job.get('url')}")
    print(f"    method    : {job.get('requestMethod')}")
    print(f"    schedule  : {json.dumps(job.get('schedule'))}")
    print(f"    lastStatus: {job.get('lastStatus')}  lastExec: {job.get('lastExecution')}")

    dstatus, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
    details = (dbody or {}).get("jobDetails") if isinstance(dbody, dict) else None
    if details:
        headers = details.get("extendedData", {}).get("headers", {}) or {}
        for name, value in headers.items():
            if name.lower() == "authorization":
                shown = value[:16] + "..." + value[-4:] if len(value) > 22 else "***"
            else:
                shown = value
            print(f"    header    : {name}: {shown}")
        print(f"    body      : {details.get('extendedData', {}).get('body')}")
        print(f"    notify    : {json.dumps(details.get('notification'))}")
    print()

hstatus, hbody = cron_api("GET", "/jobs", api_key)
print("=== history of each job ===")
for job in jobs:
    hs, hb = cron_api("GET", f"/jobs/{job['jobId']}/history", api_key)
    print(f"job {job['jobId']} -> HTTP {hs}")
    if isinstance(hb, dict):
        for item in hb.get("history", [])[-8:]:
            import datetime
            when = datetime.datetime.fromtimestamp(item.get("date", 0),
                                                  datetime.timezone.utc)
            print(f"   {when:%Y-%m-%d %H:%M} UTC  status={item.get('status')} "
                  f"http={item.get('httpStatus')} {item.get('statusText')}")
