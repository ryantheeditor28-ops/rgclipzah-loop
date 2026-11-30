"""Prove the YouTube upload path works, without publishing anything.

Opens a real resumable upload session with the channel's own credentials
and the metadata the poster would use, then abandons it. The session
initialisation is the step that fails when the daily upload quota is used
up ("uploadLimitExceeded"), so a successful session proves the next real
upload will be accepted.

No video is created and no upload quota is spent - the bytes are never sent.

Usage:
    python scripts_agency/youtube_upload_check.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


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


load_env()

UPLOAD_INIT_URL = "https://www.googleapis.com/upload/youtube/v3/videos"


def main() -> int:
    from agency.poster import oauth

    token = oauth.token() if hasattr(oauth, "token") else None
    if not token:
        res = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": os.environ["YT_CLIENT_ID"],
                "client_secret": os.environ["YT_CLIENT_SECRET"],
                "refresh_token": os.environ["YT_REFRESH_TOKEN"],
                "grant_type": "refresh_token",
            },
            timeout=30,
        )
        token = res.json()["access_token"]

    metadata = {
        "snippet": {
            "title": "upload path check",
            "description": "session only - nothing is uploaded",
            "tags": ["check"],
            "categoryId": "1",
        },
        "status": {"selfDeclaredMadeForKids": False, "privacyStatus": "public"},
    }

    size = 1024 * 1024
    resp = requests.post(
        UPLOAD_INIT_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        json=metadata,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(size),
            "X-Upload-Content-Type": "video/mp4",
        },
        timeout=60,
    )
    print(f"upload session init: HTTP {resp.status_code}")
    if resp.status_code >= 400:
        print(resp.text[:900])
        if "uploadLimitExceeded" in resp.text:
            print("\n=> the daily upload quota is used up - YouTube would be skipped")
        return 1
    location = resp.headers.get("Location", "")
    print(f"session opened: {location[:110]}...")
    print("\n=> YouTube will accept an upload. Quota is fine.")
    print("   (the session was abandoned - no video was created)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
