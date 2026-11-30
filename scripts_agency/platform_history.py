"""Trace when the repost platform list changed, and why.

Usage:
    python scripts_agency/platform_history.py [platform]
"""
from __future__ import annotations

import json
import subprocess
import sys

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
PLATFORM = sys.argv[1] if len(sys.argv) > 1 else "youtube"

out = subprocess.run(
    [GH, "api", f"repos/{REPO}/commits?path=repost_state.json&per_page=60"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=180,
).stdout
commits = json.loads(out or "[]")
print(f"{len(commits)} commits touching repost_state.json\n")

previous = None
for commit in commits:
    sha = commit["sha"]
    date = commit["commit"]["committer"]["date"]
    message = commit["commit"]["message"].splitlines()[0]
    raw = subprocess.run(
        [GH, "api", f"repos/{REPO}/contents/repost_state.json?ref={sha}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    ).stdout
    try:
        state = json.loads(__import__("base64").b64decode(json.loads(raw)["content"]))
    except Exception:  # noqa: BLE001
        continue
    platforms = state.get("config", {}).get("video_platforms")
    if platforms != previous:
        print(f"{date}  {sha[:8]}  video_platforms={platforms}")
        print(f"    {message}")
        previous = platforms
