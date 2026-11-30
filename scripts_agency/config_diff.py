"""Compare the repost config across two commits.

Usage:
    python scripts_agency/config_diff.py <sha-a> <sha-b>
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
KEYS = ("mode", "enabled", "video_platforms", "image_platforms", "daily_cap",
        "daily_image_cap", "daily_video_cap", "min_post_gap_h",
        "post_gap_slack_min", "max_age_h", "interval_minutes")


def config_at(sha: str) -> dict:
    raw = subprocess.run(
        [GH, "api", f"repos/{REPO}/contents/repost_state.json?ref={sha}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    ).stdout
    state = json.loads(base64.b64decode(json.loads(raw)["content"]))
    return state.get("config", {})


def main() -> int:
    a, b = sys.argv[1], sys.argv[2]
    ca, cb = config_at(a), config_at(b)
    print(f"{'key':<22} {a[:8]}  ->  {b[:8]}")
    for key in KEYS:
        va, vb = ca.get(key), cb.get(key)
        mark = "   " if va == vb else " * "
        print(f"{mark}{key:<20} {va!r}  ->  {vb!r}")
    print("\n* = changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
