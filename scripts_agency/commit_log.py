"""List the non-state commits in a date window, so a change can be traced."""
from __future__ import annotations

import json
import subprocess
import sys

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
SINCE = sys.argv[1] if len(sys.argv) > 1 else "2026-11-27T00:00:00Z"
UNTIL = sys.argv[2] if len(sys.argv) > 2 else "2026-11-30T20:00:00Z"

out = subprocess.run(
    [GH, "api",
     f"repos/{REPO}/commits?since={SINCE}&until={UNTIL}&per_page=100"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
    timeout=180,
).stdout
for commit in json.loads(out or "[]"):
    message = commit["commit"]["message"].splitlines()[0]
    if message.startswith("loop state"):
        continue
    files = [f["filename"] for f in commit.get("files", [])]
    print(f"{commit['commit']['committer']['date']}  {commit['sha'][:8]}  {message}")
    for name in files:
        print(f"      {name}")
