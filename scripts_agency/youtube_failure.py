"""Find the YouTube failure that paused the platform.

Usage:
    python scripts_agency\youtube_failure.py <since> <until>
"""
from __future__ import annotations

import json
import subprocess
import sys

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
SINCE = sys.argv[1] if len(sys.argv) > 1 else "2026-11-28T04:00:00Z"
UNTIL = sys.argv[2] if len(sys.argv) > 2 else "2026-11-28T09:00:00Z"


def gh(args: list[str]) -> str:
    return subprocess.run([GH, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300).stdout


runs = json.loads(gh([
    "api",
    f"repos/{REPO}/actions/runs?created={SINCE}..{UNTIL}&per_page=40",
]) or "{}")
items = runs.get("workflow_runs", [])
print(f"{len(items)} runs between {SINCE} and {UNTIL}\n")

for run in items:
    if run.get("name") != "RGCIPZAH repost loop":
        continue
    print(f"--- run {run['id']} {run['created_at']} {run['conclusion']}")
    log = gh(["run", "view", str(run["id"]), "--repo", REPO, "--log"])
    for line in log.splitlines():
        low = line.lower()
        if any(word in low for word in (
                "youtube", "quota", "upload", "exceed", "forbidden",
                "403", "400", "failed")):
            print("   ", line[-220:])
    print()
