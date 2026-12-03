"""Print the metadata of one YouTube URL as UTF-8 JSON (no console codepage loss).

Usage:
    python scripts_agency/havoc_probe.py https://www.youtube.com/shorts/sJ_smuC5JrU
"""
from __future__ import annotations

import json
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

URL = sys.argv[1] if len(sys.argv) > 1 else "https://www.youtube.com/shorts/sJ_smuC5JrU"

res = subprocess.run(
    ["python", "-m", "yt_dlp", "--skip-download", "--no-warnings", "--dump-single-json", URL],
    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
)
if res.returncode != 0 or not (res.stdout or "").strip():
    print("FAILED:", (res.stderr or "")[-400:])
    raise SystemExit(1)

meta = json.loads(res.stdout)
out = {
    "id": meta.get("id"),
    "title": meta.get("title"),
    "channel": meta.get("channel"),
    "channel_id": meta.get("channel_id"),
    "uploader_id": meta.get("uploader_id"),
    "duration": meta.get("duration"),
    "width": meta.get("width"),
    "height": meta.get("height"),
    "timestamp": meta.get("timestamp"),
    "upload_date": meta.get("upload_date"),
    "view_count": meta.get("view_count"),
    "description": meta.get("description"),
}
print(json.dumps(out, indent=2, ensure_ascii=False))
