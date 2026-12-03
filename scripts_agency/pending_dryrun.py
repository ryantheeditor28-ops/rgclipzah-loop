"""Dry-run the queued one-off: download -> branded edit -> package, never post.

Prints the package id and the exact captions that would go out, so the title
and description can be checked (no song names, no source credit line).

Usage:
    python scripts_agency/pending_dryrun.py [hook]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agency import queue, repost  # noqa: E402
from agency.config import load_config  # noqa: E402

URL = "https://www.youtube.com/shorts/sJ_smuC5JrU"

# never upload from a dry run
repost._post_now = lambda meta, cfg: [  # type: ignore[assignment]
    {"platform": p, "ok": True, "url": "(dry-run - not uploaded)"} for p in meta["posts"]]

state = repost.load_state()
rcfg = repost.normalize_config(state["config"])
agency = load_config()
pending = {
    "url": URL,
    "platforms": ["youtube", "instagram", "facebook"],
    "hook": (sys.argv[1] if len(sys.argv) > 1 else "").strip(),
}
entry, err = repost._run_pending_post(state, rcfg, agency, pending)
print("entry:", json.dumps(entry, indent=2, ensure_ascii=False))
if err:
    print("error:", err)
    raise SystemExit(1)

meta = queue.load_meta(entry["package"])
print("\npackage platforms:", list(meta["posts"]))
print("source title:", meta["source"]["title"])
print("source desc :", repr(meta["source"]["description"])[:120])
for platform in meta["posts"]:
    cap = queue.get_caption(meta, platform)
    print(f"\n=== {platform} ===")
    for key, val in cap.items():
        print(f"{key}: {val}")
