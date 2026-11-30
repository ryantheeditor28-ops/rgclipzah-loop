"""Dry-run one repost cycle for the split source, without posting anything.

Runs the real `run_cycle` against the real state file, but with the mode
switched to "gate" so the clip is packaged and never sent. The state file
is restored afterwards, so nothing is consumed.

Usage:
    python scripts_agency/dry_run_split.py [source-ident]
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency import repost  # noqa: E402

STATE = ROOT / "repost_state.json"
BACKUP = ROOT / "media" / "repost" / "state-backup.json"


def main() -> int:
    ident = "UCbBFrlkYfMyRXelvmfEL1zw"
    for arg in sys.argv[1:]:
        if not arg.startswith("--"):
            ident = arg.strip()
            break

    state = json.loads(STATE.read_text(encoding="utf-8"))
    source = next((s for s in state["config"]["sources"]
                   if s.get("ident") == ident or s.get("id") == ident), None)
    if source is None:
        print(f"no source with ident {ident!r}")
        return 1
    print(f"source: {source.get('kind')} {source.get('ident')}  url={source.get('url')}")
    print(f"        split={source.get('split')}  split_max={source.get('split_max')}")

    BACKUP.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(STATE, BACKUP)
    keep = "--keep" in sys.argv
    try:
        state["config"]["mode"] = "gate"
        state["config"]["min_post_gap_h"] = 0
        STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")

        result = repost.run_cycle(only_source=source["id"], max_items=1)
        print(f"\nresult ok={result.get('ok')}")
        print(f"summary: {result.get('summary')}")
        for item in result.get("items", []):
            print(f"  key    : {item.get('key')}")
            print(f"  title  : {item.get('title')}")
            print(f"  status : {item.get('status')}")
            print(f"  detail : {item.get('detail')}")
            print(f"  package: {item.get('package')}")
    finally:
        if keep:
            print("\nlive state KEPT (--keep)")
        else:
            shutil.copy2(BACKUP, STATE)
            print("\nlive state restored")

    return 0


if __name__ == "__main__":
    sys.exit(main())
