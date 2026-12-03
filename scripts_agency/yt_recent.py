"""Print the title + description of the latest uploads on the RGCIPZAH channel.

Usage:
    python scripts_agency/yt_recent.py [count]
"""
from __future__ import annotations

import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agency.config import env  # noqa: E402

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 3


def token() -> str:
    res = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": env("YT_CLIENT_ID"),
            "client_secret": env("YT_CLIENT_SECRET"),
            "refresh_token": env("YT_REFRESH_TOKEN"),
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    return res.json()["access_token"]


h = {"Authorization": f"Bearer {token()}"}
ch = requests.get(
    "https://www.googleapis.com/youtube/v3/channels",
    params={"part": "contentDetails", "mine": "true"}, headers=h, timeout=30,
).json()["items"][0]
uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
items = requests.get(
    "https://www.googleapis.com/youtube/v3/playlistItems",
    params={"part": "snippet", "playlistId": uploads, "maxResults": COUNT},
    headers=h, timeout=30,
).json().get("items", [])
for it in items:
    vid = it["snippet"]["resourceId"]["videoId"]
    sn = requests.get(
        "https://www.googleapis.com/youtube/v3/videos",
        params={"part": "snippet", "id": vid}, headers=h, timeout=30,
    ).json()["items"][0]["snippet"]
    print("=" * 60)
    print("TITLE:", sn.get("title"))
    print("PUBLISHED:", sn.get("publishedAt"))
    print("DESCRIPTION:")
    print(sn.get("description", ""))
