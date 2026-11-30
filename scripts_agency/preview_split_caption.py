"""Print the caption a split source produces, so the wording can be checked.

Runs the same packaging + caption engine the worker uses, but posts nothing.

Usage:
    python scripts_agency/preview_split_caption.py [youtube-url]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency import repost, seo  # noqa: E402

DEFAULT_URL = "https://www.youtube.com/watch?v=jB7pM4CfYxE"


def main() -> int:
    url = sys.argv[1].strip() if len(sys.argv) > 1 else DEFAULT_URL
    video_id = url.split("v=")[-1].split("&")[0]
    item = {"key": f"youtube:{video_id}", "url": url, "permalink": url,
            "title": repost.SPLIT_TITLE, "kind": "video", "author": "@Hh Hh",
            "description": ""}
    source = {"id": "testsrc", "kind": "youtube", "ident": "TEST",
              "split": True, "split_max": 12, "edit": True}
    state = {"seen": {}, "split_segments": {}}

    result = repost._download_split(item, source, state)
    if not result["file"]:
        print("FAILED:", result["why"])
        return 1
    print("scenes:")
    for i, (start, length) in enumerate(state["split_segments"][item["key"]]):
        print(f"  {i + 1:>2}. {start:>7.1f}s + {length:>5.1f}s")
    print()

    clip = repost._edit_video(result["file"], item, window=result["trim"],
                              job_key=f"{item['key']}#0")
    if not clip:
        print("FAILED: edit produced nothing")
        return 1

    agency_cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    rcfg = dict(repost._DEFAULTS)
    rcfg.update(agency_cfg.get("repost", {}))
    meta = repost._package(item, clip, rcfg, agency_cfg, edited=True)
    caps = seo.fill_captions(meta, cfg=agency_cfg)

    for platform, cap in caps.items():
        print(f"===== {platform} =====")
        if isinstance(cap, dict):
            for key, value in cap.items():
                print(f"  {key}: {value}")
        else:
            print(f"  {cap}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
