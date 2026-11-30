"""How often does GitHub's own scheduler actually fire on this repo?

The cron-job.org trigger is the real one; `on: schedule` is the backstop.
This counts schedule events vs workflow_dispatch events over the repo's
history, and shows how late the scheduled runs landed.

Usage:
    python scripts_agency/schedule_health.py [repo]
"""
from __future__ import annotations

import collections
import datetime
import json
import subprocess
import sys

REPO = sys.argv[1] if len(sys.argv) > 1 else "ryantheeditor28-ops/rgclipzah-loop"
GH = r"C:\Program Files\GitHub CLI\gh.exe"


def gh(args: list[str]) -> object:
    out = subprocess.run([GH, *args], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=120)
    return json.loads(out.stdout or "[]")


runs = gh(["api", f"repos/{REPO}/actions/runs?per_page=100"])
items = runs.get("workflow_runs", []) if isinstance(runs, dict) else []

by_event = collections.Counter(r.get("event") for r in items)
print(f"last {len(items)} runs:")
for event, n in by_event.most_common():
    print(f"  {n:>4}  {event}")

scheduled = sorted(
    (r for r in items if r.get("event") == "schedule"),
    key=lambda r: r["created_at"],
)
print(f"\nscheduled runs ({len(scheduled)}):")
for run in scheduled:
    when = datetime.datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))
    print(f"  {run['created_at']}  {run['status']}/{run['conclusion']}  "
          f"id={run['id']}")

if len(items) >= 2:
    span = (datetime.datetime.fromisoformat(items[0]["created_at"].replace("Z", "+00:00"))
            - datetime.datetime.fromisoformat(items[-1]["created_at"].replace("Z", "+00:00")))
    hours = span.total_seconds() / 3600
    print(f"\nwindow covered: {hours:.1f} hours")
    print(f"  schedule events: {len(scheduled)}  -> {len(scheduled) / hours * 24:.1f} per day")
    print(f"  dispatch events: {by_event.get('workflow_dispatch', 0)}  -> "
          f"{by_event.get('workflow_dispatch', 0) / hours * 24:.1f} per day")
