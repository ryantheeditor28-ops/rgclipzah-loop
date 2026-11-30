"""Move a source up or down in the repost source order.

The worker takes the FIRST source with fresh items, so the list is a drain
order: source 1 posts until it runs dry, then source 2 takes over. A source
added at the end can sit unused for weeks.

Usage:
    python scripts_agency/move_source.py <ident> --first
    python scripts_agency/move_source.py <ident> --up
    python scripts_agency/move_source.py <ident> --down
    python scripts_agency/move_source.py --list
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "repost_state.json"


def main() -> int:
    if len(sys.argv) < 2 or "--list" in sys.argv:
        state = json.loads(STATE.read_text(encoding="utf-8"))
        for i, src in enumerate(state["config"]["sources"]):
            flags = []
            if src.get("split"):
                flags.append("split")
            if not src.get("enabled", True):
                flags.append("disabled")
            print(f"  {i:>2}. {src.get('kind')} {src.get('ident')} "
                  f"{'[' + ','.join(flags) + ']' if flags else ''}")
        return 0

    ident = sys.argv[1].strip()
    state = json.loads(STATE.read_text(encoding="utf-8"))
    sources = state["config"]["sources"]

    index = next((i for i, s in enumerate(sources)
                  if s.get("ident") == ident or s.get("id") == ident), None)
    if index is None:
        print(f"no source with ident {ident!r}")
        return 1

    src = sources.pop(index)
    if "--first" in sys.argv:
        sources.insert(0, src)
    elif "--up" in sys.argv:
        sources.insert(max(0, index - 1), src)
    elif "--down" in sys.argv:
        sources.insert(min(len(sources), index + 1), src)
    else:
        sources.insert(index, src)

    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    for i, s in enumerate(sources):
        if s is src:
            print(f"moved {ident!r} to position {i}")
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
