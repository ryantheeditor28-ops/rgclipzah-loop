"""Work out when the PAT inside the cron job expires.

GitHub does not expose a fine-grained PAT's expiry over the REST API, so
this probes for the token's own metadata in the places it does show up:

  * the "List your fine-grained personal access tokens" endpoint
    (needs a token with the right account permissions)
  * the OAuth scope headers, which for a classic PAT name the window

If none of that works, it falls back to reporting that the expiry is
only visible on the GitHub settings page.

Usage:
    python scripts_agency/pat_expiry.py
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
USER = "ryantheeditor28-ops"

# Endpoints that might list PATs. Fine-grained PATs are visible only to
# a token that can read the account's own tokens.
CANDIDATES = [
    ("GET", f"https://api.github.com/users/{USER}/tokens"),
    ("GET", f"https://api.github.com/users/{USER}/fine-grained-tokens"),
    ("GET", "https://api.github.com/user/token"),
    ("GET", f"https://api.github.com/users/{USER}/keys?per_page=1"),
]


def call(url: str, token: str, method: str = "GET") -> tuple[int, str, dict]:
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), {}


def main() -> int:
    token = subprocess.run([GH, "auth", "token"], capture_output=True, text=True,
                           timeout=120).stdout.strip()
    if not token:
        print("no gh token")
        return 1
    print("probing for PAT metadata endpoints...\n")
    for method, url in CANDIDATES:
        status, body, headers = call(url, token, method)
        note = ""
        if status == 200:
            try:
                data = json.loads(body)
                note = f" -> {json.dumps(data)[:300]}"
            except json.JSONDecodeError:
                note = f" -> {body[:200]}"
        elif status in (401, 403):
            note = " (needs more scope)"
        else:
            note = f" {body[:120]}"
        print(f"  {status} {url}{note}")

    print("\nscopes on the gh token:")
    status, body, headers = call("https://api.github.com/user", token)
    for name, value in headers.items():
        if "scope" in name.lower():
            print(f"  {name}: {value}")

    print("\n=> A fine-grained PAT's expiry is only visible in the browser:")
    print("   GitHub -> Settings -> Developer settings ->")
    print("   Personal access tokens -> Fine-grained tokens")
    return 0


if __name__ == "__main__":
    sys.exit(main())
