"""Report the OAuth scopes GitHub accepts for the dispatch endpoint.

The response headers name the accepted classic-PAT scopes, which tells us
the minimum a classic token would need (and therefore whether a
narrower OAuth token could replace the fine-grained PAT).

Usage:
    python scripts_agency/scope_probe.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
DISPATCH = f"https://api.github.com/repos/{REPO}/actions/workflows/loop.yml/dispatches"


def main() -> int:
    token = subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                           timeout=120).stdout.strip()
    req = urllib.request.Request(DISPATCH, data=json.dumps({"ref": "master"}).encode(),
                                 method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            print(f"HTTP {resp.status}")
            headers = resp.headers
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}")
        headers = exc.headers or {}
    for name, value in headers.items():
        low = name.lower()
        if "scope" in low or "expir" in low or "permission" in low:
            print(f"  {name}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
