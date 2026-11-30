"""Test whether the gh CLI's OAuth token can drive the cron trigger.

The gho_ token is an OAuth token, not a PAT. OAuth tokens issued by the
GitHub CLI do not have a fixed expiry the way a PAT does, which makes
them a candidate for a trigger that has to survive forever.

Usage:
    python scripts_agency/gho_test.py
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


def gh_token() -> str:
    out = subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                         timeout=120).stdout
    return out.strip()


def call(url: str, token: str, method: str = "GET",
         payload: dict | None = None) -> tuple[int, str, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), {}


def main() -> int:
    token = gh_token()
    if not token:
        print("no gh token")
        return 1
    print(f"token {token[:8]}...{token[-4:]} ({len(token)} chars)\n")

    status, body, headers = call("https://api.github.com/user", token)
    print(f"GET /user -> HTTP {status}")
    for name, value in headers.items():
        low = name.lower()
        if "scope" in low or "expir" in low:
            print(f"  {name}: {value}")

    print("\ndispatch test:")
    status, body, _ = call(DISPATCH, token, method="POST", payload={"ref": "master"})
    print(f"  HTTP {status} {'(204 = accepted)' if status == 204 else body[:200]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
