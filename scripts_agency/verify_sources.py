"""Verify the source list and the seen-history migration.

Checks:
  * every youtube source resolves to a distinct channel id
  * no two sources point at the same channel
  * the number of seen keys is unchanged by the id rename
  * the global dedupe recognises keys that live under any source id
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency import repost  # noqa: E402

state = json.loads((ROOT / "repost_state.json").read_text(encoding="utf-8"))
sources = state["config"]["sources"]
seen = state.get("seen", {})

print(f"sources: {len(sources)}")
print(f"seen ids: {len(seen)}   total seen keys: {sum(len(v) for v in seen.values())}")

# duplicate detection
by_channel: dict[str, list[str]] = {}
for src in sources:
    if src.get("kind") != "youtube":
        continue
    by_channel.setdefault(src["ident"], []).append(src.get("url", ""))

dupes = {k: v for k, v in by_channel.items() if len(v) > 1}
print(f"\nduplicate youtube channels: {dupes if dupes else 'none'}")

# ids must be unique and match the ident hash
bad_ids = []
for src in sources:
    want = repost.hashlib.sha1(f"{src['kind']}:{src['ident']}".encode()).hexdigest()[:8]
    if src["id"] != want:
        bad_ids.append((src["ident"], src["id"], want))
print(f"ids inconsistent with ident: {bad_ids if bad_ids else 'none'}")

# seen history must still cover what was posted
posted_keys = {i.get("key") for i in state.get("items", []) if i.get("status") == "posted"}
seen_keys = {k for keys in seen.values() for k in keys}
missing = posted_keys - seen_keys
print(f"posted items not in seen history: {len(missing)} {sorted(missing)[:5] if missing else ''}")

# global dedupe sanity
probe = sorted(seen_keys)[0] if seen_keys else "youtube:ZZZZZZZZZZZZ"
print(f"\n_seen_anywhere({probe!r}) -> {repost._seen_anywhere(state, probe)}")
print(f"_seen_anywhere('youtube:NEVERSEEN000') -> "
      f"{repost._seen_anywhere(state, 'youtube:NEVERSEEN000')}")

# every source id must have a seen bucket
missing_buckets = [s["id"] for s in sources if s["id"] not in seen]
print(f"\nsources with no seen bucket: {missing_buckets if missing_buckets else 'none'}")
print(f"orphan seen ids (no source): "
      f"{[i for i in seen if i not in {s['id'] for s in sources}]}")
