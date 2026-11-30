"""Read the live repost state straight from GitHub and summarise it."""
from __future__ import annotations

import collections
import json
import subprocess
import sys

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"


def main() -> int:
    raw = subprocess.run(
        [GH, "api", f"repos/{REPO}/contents/repost_state.json?ref=master"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    ).stdout
    data = json.loads(raw)
    state = json.loads(__import__("base64").b64decode(data["content"]))

    print(f"sources       : {len(state['config']['sources'])}")
    print(f"seen keys     : {sum(len(v) for v in state.get('seen', {}).values())}")
    print(f"split cached  : {len(state.get('split_segments', {}))} compilations")
    print(f"items         : {len(state.get('items', []))}")

    items = state.get("items", [])
    posted = [i for i in items if i.get("status") == "posted"]
    print(f"\n=== last {min(8, len(items))} items ===")
    for item in items[-8:]:
        print(f"  {item.get('at')}  {item.get('source')}  {item.get('key')}")
        print(f"      {item.get('status')}: {(item.get('detail') or '')[:170]}")
        for res in item.get("results", []):
            print(f"      -> {res.get('platform')}: ok={res.get('ok')} "
                  f"{res.get('url') or res.get('error')}")

    counts = collections.Counter(i.get("source") for i in posted)
    print("\n=== posts by source ===")
    for name, n in counts.most_common():
        print(f"  {n:>3}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
