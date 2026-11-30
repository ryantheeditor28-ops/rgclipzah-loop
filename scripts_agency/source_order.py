"""Show the source list order and which sources actually posted recently."""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

state = json.loads((ROOT / "repost_state.json").read_text(encoding="utf-8"))
print("=== source order ===")
for i, src in enumerate(state["config"]["sources"]):
    print(f"  {i:>2}. {src.get('kind')} {src.get('ident')}  "
          f"max_per_run={src.get('max_per_run')}  split={src.get('split', False)}")

counts = collections.Counter(
    item.get("source") for item in state.get("items", []) if item.get("status") == "posted"
)
print("\n=== posts by source (last 100 items) ===")
for name, n in counts.most_common():
    print(f"  {n:>3}  {name}")
