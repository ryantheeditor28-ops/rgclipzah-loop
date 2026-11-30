"""Local test of the compilation-split pipeline (no posting).

Runs the exact code path the repost worker uses for a `split` source:
  1. first pass  - download the whole video, find the scenes, cache them
  2. render      - cut one scene out and run it through the vertical edit
  3. second pass - download just that scene as a byte range and render it

Usage:
    python scripts_agency/test_split.py [youtube-url]
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency import repost  # noqa: E402

DEFAULT_URL = "https://www.youtube.com/watch?v=jB7pM4CfYxE"


def probe(path: Path) -> str:
    out = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries",
         "format=duration:stream=width,height,codec_type",
         "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    try:
        data = json.loads(out.stdout)
    except json.JSONDecodeError:
        return "unreadable"
    dur = float(data.get("format", {}).get("duration") or 0)
    streams = []
    for s in data.get("streams", []):
        if s.get("codec_type") == "video":
            streams.append(f"{s.get('width')}x{s.get('height')}")
    return f"{dur:.1f}s  {'/'.join(streams) or 'no video'}"


def main() -> int:
    url = sys.argv[1].strip() if len(sys.argv) > 1 else DEFAULT_URL
    video_id = url.split("v=")[-1].split("&")[0]
    item = {"key": f"youtube:{video_id}", "url": url, "permalink": url,
            "title": "45", "kind": "video", "author": "@Hh Hh"}
    source = {"id": "testsrc", "kind": "youtube", "ident": "TEST",
              "split": True, "split_max": 12, "edit": True}
    state = {"seen": {}, "split_segments": {}}

    print("=== pass 1: full download + scene detection ===")
    result = repost._download_split(item, source, state)
    if not result["file"]:
        print("FAILED:", result["why"])
        return 1
    print(f"  file      : {result['file']}  ({result['file'].stat().st_size / 1e6:.1f} MB, {probe(result['file'])})")
    print(f"  scene     : {result['index'] + 1}  bounds={result['bounds']}  trim={result['trim']}")
    print(f"  cached    : {len(state['split_segments'].get(item['key'], []))} scenes")

    print("\n=== render the scene ===")
    job_key = f"{item['key']}#{result['index']}"
    clip = repost._edit_video(result["file"], item, window=result["trim"], job_key=job_key)
    if not clip:
        print("FAILED: edit produced nothing")
        return 1
    print(f"  clip      : {clip}  ({clip.stat().st_size / 1e6:.1f} MB, {probe(clip)})")

    print("\n=== pass 2: cached scenes, section-only download ===")
    repost._mark_seen(state, source["id"], job_key)
    result2 = repost._download_split(item, source, state)
    if not result2["file"]:
        print("FAILED:", result2["why"])
        return 1
    print(f"  file      : {result2['file']}  ({result2['file'].stat().st_size / 1e6:.1f} MB, {probe(result2['file'])})")
    print(f"  scene     : {result2['index'] + 1}  bounds={result2['bounds']}  trim={result2['trim']}")
    clip2 = repost._edit_video(result2["file"], item, window=result2["trim"],
                               job_key=f"{item['key']}#{result2['index']}")
    if not clip2:
        print("FAILED: edit produced nothing")
        return 1
    print(f"  clip      : {clip2}  ({clip2.stat().st_size / 1e6:.1f} MB, {probe(clip2)})")

    print("\nOK - both paths work")
    return 0


if __name__ == "__main__":
    sys.exit(main())
