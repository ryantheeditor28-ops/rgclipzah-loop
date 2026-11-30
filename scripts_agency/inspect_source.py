"""Dump the raw discovery result for one source, including fields the
normal listing hides: author, permalink, description, duration, upload date.

Usage:
    python scripts_agency/inspect_source.py <ident-or-url> [count]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency import repost  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    needle = sys.argv[1].strip()
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 12

    cfg = repost.normalize_config(repost.load_state()["config"])
    matches = [s for s in cfg["sources"]
               if needle.lower() in s["ident"].lower() or needle.lower() in s["url"].lower()]
    if not matches:
        print(f"no source matches {needle!r}")
        return 1

    src = matches[0]
    print(f"=== {src['kind']} {src['ident']}  ({src['url']}) ===")
    found = repost.discover(src, cfg)
    print(f"discovery returned {len(found)} item(s)\n")
    for item in found[:limit]:
        print(f"key       : {item.get('key')}")
        print(f"title     : {item.get('title')!r}")
        print(f"author    : {item.get('author')!r}")
        print(f"permalink : {item.get('permalink')}")
        print(f"duration  : {item.get('duration')}")
        print(f"date      : {item.get('upload_date') or item.get('timestamp')}")
        print(f"desc      : {(item.get('description') or '')[:160]!r}")
        print("-" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
