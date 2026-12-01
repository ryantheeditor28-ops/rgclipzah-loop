"""Can the watchdog mint its own trigger credential?

A GitHub OAuth authorization (`POST /authorizations`) creates a token with
an explicit scope list. Unlike a PAT, an OAuth token has no fixed
expiry, and unlike the broad `gh` CLI token it can be scoped down to
just what the trigger needs.

If that works, the watchdog can mint a fresh token whenever it needs one
and push it into the cron-job.org job - no PAT to expire, no browser
step, no human in the loop.

Usage:
    python scripts_agency\mint_token.py [--dry-run]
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

# The narrowest classic scopes that could work for a public repo:
#   public_repo  - read/write the public repo
#   workflow     - dispatch workflows
# `repo` (all private repos) is deliberately NOT requested.
SCOPES = "public_repo,workflow"


def gh_token() -> str:
    return subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                          timeout=120).stdout.strip()


def call(url: str, token: str, method: str = "GET",
         payload: dict | None = None,
         headers: dict | None = None) -> tuple[int, str, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    for name, value in (headers or {}).items():
        req.add_header(name, value)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), {}


def main() -> int:
    dry = "--dry-run" in sys.argv
    parent = gh_token()
    if not parent:
        print("no gh token")
        return 1
    print(f"parent token {parent[:8]}...{parent[-4:]}\n")

    print(f"=== creating an OAuth token with scopes: {SCOPES} ===")
    status, body, headers = call(
        "https://api.github.com/authorizations",
        parent,
        method="POST",
        payload={
            "scopes": SCOPES.split(","),
            "note": "rgclipzah cron trigger",
            "note_url": "https://github.com/ryantheeditor28-ops/rgclipzah-loop",
        },
        headers={"X-GitHub-Api-Version": "2022-11-28"},
    )
    print(f"POST /authorizations -> HTTP {status}")
    if status not in (200, 201):
        print(f"  {body[:500]}")
        return 1
    data = json.loads(body)
    token = data.get("token", "")
    print(f"  minted token {token[:8]}...{token[-4:]} ({len(token)} chars)")
    print(f"  scopes: {data.get('scopes')}")
    print(f"  token expiry field: {data.get('expires_at')}")

    print("\n=== can it dispatch the public repo's workflow? ===")
    status, body, _ = call(DISPATCH, token, method="POST", payload={"ref": "master"})
    print(f"  HTTP {status} {'(204 = accepted)' if status == 204 else body[:250]}")

    print("\n=== can it read the private repos? (it must NOT) ===")
    for repo in ("grand6-loop", "pixel-factory", "paxiul-shorts"):
        status, _, _ = call(f"https://api.github.com/repos/ryantheeditor28-ops/{repo}",
                            token)
        print(f"  {repo:20s} HTTP {status}")

    if dry:
        print("\n--dry-run: leaving the token in place (delete it manually)")
        return 0

    print("\n=== deleting the token (test only) ===")
    aid = data.get("id")
    status, body, _ = call(f"https://api.github.com/authorizations/{aid}", parent,
                            method="DELETE")
    print(f"  DELETE -> HTTP {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
