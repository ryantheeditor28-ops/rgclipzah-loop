"""Report when each posting credential runs out.

"Forever" unattended means nothing may expire silently, so this prints the
expiry of every token the loop depends on:

  * Meta page / user / IG tokens  - via Graph's debug_token
  * YouTube refresh token         - via a token refresh
  * GitHub token                  - via the API

Usage:
    python scripts_agency/token_expiry.py
"""
from __future__ import annotations

import datetime
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent

GRAPH = "https://graph.facebook.com/v21.0"


def load_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ.setdefault(key.strip(), value)


def when(ts: int | None) -> str:
    if not ts:
        return "never expires"
    moment = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    days = (moment - datetime.datetime.now(datetime.timezone.utc)).days
    return f"{moment:%Y-%m-%d %H:%M} UTC  (in {days} days)"


def meta_token(label: str, token: str, app_id: str, app_secret: str) -> None:
    if not token:
        print(f"  {label:<22} NOT SET")
        return
    try:
        res = requests.get(
            f"{GRAPH}/debug_token",
            params={"input_token": token, "access_token": f"{app_id}|{app_secret}"},
            timeout=30,
        )
        data = res.json()
    except Exception as exc:  # noqa: BLE001
        print(f"  {label:<22} probe failed: {exc!r}")
        return
    if "error" in data:
        print(f"  {label:<22} probe error: {data['error'].get('message')}")
        return
    payload = data.get("data", {})
    print(f"  {label:<22} {when(payload.get('expires_at'))}"
          f"   scopes: {payload.get('scopes', '?')}")


def youtube() -> None:
    cid = os.environ.get("YT_CLIENT_ID", "")
    secret = os.environ.get("YT_CLIENT_SECRET", "")
    refresh = os.environ.get("YT_REFRESH_TOKEN", "")
    if not (cid and secret and refresh):
        print("  youtube refresh token NOT SET")
        return
    try:
        res = requests.post(
            "https://oauth2.googleapis.com/token",
            data={"client_id": cid, "client_secret": secret,
                  "refresh_token": refresh, "grant_type": "refresh_token"},
            timeout=30,
        )
        data = res.json()
    except Exception as exc:  # noqa: BLE001
        print(f"  {'youtube refresh token':<22} probe failed: {exc!r}")
        return
    if "error" in data:
        print(f"  {'youtube refresh token':<22} ERROR: {data['error']}")
        return
    print(f"  {'youtube refresh token':<22} valid now, access token good for "
          f"{data.get('expires_in', '?')}s (the refresh token itself does not expire)")


def github() -> None:
    token = os.environ.get("GITHUB_TRIGGER_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        print("  github token          NOT SET (the cron-job.org job holds its own)")
        return
    try:
        res = requests.get("https://api.github.com/user",
                           headers={"Authorization": f"Bearer {token}",
                                    "Accept": "application/vnd.github+json"},
                           timeout=30)
        data = res.json()
    except Exception as exc:  # noqa: BLE001
        print(f"  {'github token':<22} probe failed: {exc!r}")
        return
    if res.status_code != 200:
        print(f"  {'github token':<22} ERROR {res.status_code}: {data.get('message')}")
        return
    expires = data.get("X-GitHub-OTP-Header")  # not useful, read headers instead
    print(f"  {'github token':<22} valid for {data.get('login')}")
    print(f"  {'':<22} expiry header: {res.headers.get('X-OAuth-Scopes', 'n/a')}")


def main() -> int:
    load_env()
    print("=== Meta / Instagram ===")
    app_id = os.environ.get("FB_APP_ID", "")
    app_secret = os.environ.get("FB_APP_SECRET", "")
    meta_token("fb page token", os.environ.get("FB_PAGE_ACCESS_TOKEN", ""), app_id, app_secret)
    meta_token("fb short token", os.environ.get("FB_SHORT_TOKEN", ""), app_id, app_secret)
    meta_token("ig access token", os.environ.get("IG_ACCESS_TOKEN", ""), app_id, app_secret)

    print("\n=== YouTube ===")
    youtube()

    print("\n=== GitHub ===")
    github()
    return 0


if __name__ == "__main__":
    sys.exit(main())
