"""When did the platform list change, and does YouTube still work?

Usage:
    python scripts_agency/youtube_status.py
"""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"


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


import os  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

load_env()


def access_token() -> str:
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
    return res.json()["access_token"]


def main() -> int:
    token = access_token()
    print("access token: acquired")

    headers = {"Authorization": f"Bearer {token}"}

    print("\n=== latest uploads on the channel ===")
    channel = requests.get(
        "https://www.googleapis.com/youtube/v3/channels",
        params={"part": "contentDetails", "mine": "true"},
        headers=headers, timeout=30,
    ).json().get("items", [{}])[0]
    uploads = channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    if uploads:
        res = requests.get(
            "https://www.googleapis.com/youtube/v3/playlistItems",
            params={"part": "snippet,status", "playlistId": uploads, "maxResults": "5"},
            headers=headers, timeout=30,
        )
        if res.status_code == 200:
            for item in res.json().get("items", []):
                snippet = item.get("snippet", {})
                status = item.get("status", {})
                print(f"  {status.get('uploadStatus','?'):<12} "
                      f"{snippet.get('title','?')[:60]!r}")
                print(f"               privacy={status.get('privacyStatus')} "
                      f"published={snippet.get('publishedAt')} id={item.get('id')}")
        else:
            print(f"  HTTP {res.status_code}: {res.text[:300]}")

    print("\n=== daily upload quota ===")
    res = requests.get("https://youtube.googleapis.com/youtube/v3/quota",
                       headers=headers, timeout=30)
    if res.status_code == 200:
        for group in res.json().get("quota", []):
            if group.get("dimensions") == "location":
                print(f"  {group.get('metric')}: used={group.get('used')} "
                      f"limit={group.get('limit')} "
                      f"remaining={group.get('remaining')}")
                for other in group.get("other", []) or []:
                    print(f"     - {other.get('metric')}: {other.get('used')}")
    else:
        print(f"  HTTP {res.status_code}: {res.text[:200]}")

    print("\n=== channel identity ===")
    res = requests.get("https://www.googleapis.com/youtube/v3/channels",
                       params={"part": "snippet,contentDetails,status",
                               "mine": "true"},
                       headers=headers, timeout=30)
    if res.status_code == 200:
        for item in res.json().get("items", []):
            snippet = item.get("snippet", {})
            stats = snippet.get("statistics", {})
            print(f"  title   : {snippet.get('title')}")
            print(f"  id      : {item.get('id')}")
            print(f"  uploads : {item.get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads')}")
            print(f"  videos  : {stats.get('videoCount')}  views: {stats.get('viewCount')}")
    else:
        print(f"  HTTP {res.status_code}: {res.text[:300]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
