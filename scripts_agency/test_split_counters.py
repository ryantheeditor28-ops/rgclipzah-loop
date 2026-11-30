"""Unit checks for the compilation-split bookkeeping.

Covers the counters that decide whether a compilation video is still fresh:
how many scenes were used, whether it is exhausted, and how many times it
has actually failed.

Usage:
    python scripts_agency/test_split_counters.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency import repost  # noqa: E402

FAILED = []


def check(name: str, got: object, want: object) -> None:
    ok = got == want
    print(f"  {'ok  ' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" (want {want!r})"))
    if not ok:
        FAILED.append(name)


def main() -> int:
    key = "youtube:abc123"
    source_id = "src1"

    print("=== scene counting ===")
    state = {"seen": {}, "items": []}
    check("none used", repost._split_used(state, source_id, key), 0)
    check("not exhausted", repost._split_exhausted(state, source_id, key), False)

    repost._mark_seen(state, source_id, key)
    check("base key is not a scene", repost._split_used(state, source_id, key), 0)

    for n in range(4):
        repost._mark_seen(state, source_id, f"{key}#{n}")
    check("four scenes used", repost._split_used(state, source_id, key), 4)
    check("still not exhausted", repost._split_exhausted(state, source_id, key), False)

    repost._mark_seen(state, source_id, key + "#!")
    check("exhausted marker", repost._split_exhausted(state, source_id, key), True)

    print("\n=== failure counting ===")
    state = {"seen": {}, "items": [
        {"key": f"{key}#0", "status": "posted"},
        {"key": f"{key}#1", "status": "posted"},
        {"key": f"{key}#2", "status": "posted"},
        {"key": f"{key}#3", "status": "failed"},
    ]}
    check("successful scenes do not count as failures",
          repost._attempts_split(state, key), 1)
    check("a fresh video has no failures",
          repost._attempts_split({"seen": {}, "items": []}, key), 0)

    state["items"].append({"key": key, "status": "failed"})
    check("a base-key failure counts too",
          repost._attempts_split(state, key), 2)

    print("\n=== global dedupe ===")
    state = {"seen": {"srcA": ["youtube:one"], "srcB": ["youtube:two"]}}
    check("key under another source is seen",
          repost._seen_anywhere(state, "youtube:one"), True)
    check("unknown key is unseen",
          repost._seen_anywhere(state, "youtube:three"), False)

    print("\n=== source config survives normalisation ===")
    channel = "UCbBFrlkYfMyRXelvmfEL1zw"
    raw = {"sources": [{
        "id": "abc", "kind": "youtube", "ident": channel,
        "url": f"https://www.youtube.com/channel/{channel}/videos",
        "enabled": True, "max_per_run": 2, "min_score": 100, "edit": True,
        "split": True, "split_max": 12,
    }]}
    src = repost.normalize_config(raw)["sources"][0]
    check("split survives", src.get("split"), True)
    check("split_max survives", src.get("split_max"), 12)
    check("tab survives in the url", src["url"].endswith("/videos"), True)

    raw["sources"][0].pop("split")
    src = repost.normalize_config(raw)["sources"][0]
    check("no split key when not set", "split" in src, False)

    print("\n=== source order ===")
    state = {"seen": {}, "items": [], "split_segments": {}}
    check("split source is fresh with no history",
          repost._split_used(state, "s", key), 0)

    print()
    if FAILED:
        print(f"{len(FAILED)} check(s) FAILED: {FAILED}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
