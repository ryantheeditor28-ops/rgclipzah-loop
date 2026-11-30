"""Is the YouTube channel verified, and how many uploads fit in a day?

An unverified YouTube channel can only upload about 6 videos a day
(counted in Pacific Time). That is why YouTube was paused on 2026-11-28:
the loop posts every 2 hours, which is 12 a day.

Usage:
    python scripts_agency/youtube_verify.py
"""
from __future__ import annotations

import collections
import json
import os
import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, errors="replace") if False else None  # noqa: E722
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


def main() -> int:
    token = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": os.environ["YT_CLIENT_ID"],
            "client_secret": os.environ["YT_CLIENT_SECRET"],
            "refresh_token": os.environ["YT_REFRESH_TOKEN"],
            "grant_type": "refresh_token",
        },
        timeout=30,
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    print("=== channel status ===")
    res = requests.get(
        "https://www.googleapis.com/youtube/v3/channels",
        params={"part": "snippet,status,contentDetails,brandingSettings", "mine": "true"},
        headers=headers, timeout=30,
    )
    if res.status_code != 200:
        print(f"  HTTP {res.status_code}: {res.text[:300]}")
        return 1
    channel = res.json()["items"][0]
    status = channel.get("status", {})
    print(f"  title      : {channel.get('snippet', {}).get('title')}")
    print(f"  id         : {channel.get('id')}")
    print(f"  status     : {json.dumps(status, indent=2)[:900]}")

    uploads = channel.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    print("\n=== uploads per day (Pacific Time is YouTube's quota day) ===")
    per_day = collections.Counter()
    token_page = None
    for _ in range(10):
        params = {"part": "snippet", "playlistId": uploads, "maxResults": "50"}
        if token_page:
            params["pageToken"] = token_page
        data = requests.get("https://www.googleapis.com/youtube/v3/playlistItems",
                            params=params, headers=headers, timeout=30).json()
        for item in data.get("items", []):
            published = item.get("snippet", {}).get("publishedAt", "")
            if published:
                per_day[published[:10]] += 1
        token_page = data.get("nextPageToken")
        if not token_page:
            break
    for day, count in sorted(per_day.items()):
        print(f"  {day}  {count:>3} uploads")
    return 0


if __name__ == "__main__":
    sys.exit(main())
