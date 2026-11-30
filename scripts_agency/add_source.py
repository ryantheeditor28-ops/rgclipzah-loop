"""Add a source channel to the repost source list.

Usage:
    python scripts_agency/add_source.py <profile-url> [--disable] [--per-run N]
    python scripts_agency/add_source.py <youtube-url> --tab videos --split

Options:
    --tab videos|shorts   which channel tab to point at (default: /shorts)
    --split               the channel posts compilation videos: each post is
                          one scene cut out of a long upload
    --split-max N         how many scenes to take from one compilation
    --no-split            turn split mode back off

The source id is derived the same way agency/repost.py derives it:
sha1("<kind>:<ident>")[:8]. Re-running with a URL that is already in the
list updates that entry instead of creating a duplicate.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency.repost import _run_ytdlp, parse_source  # noqa: E402

STATE = ROOT / "repost_state.json"


def resolve_youtube_channel(url: str) -> tuple[str, str] | None:
    """(canonical_channel_id, channel_url) for a YouTube profile URL.

    The same creator is reachable as @handle and as /channel/UC..., and those
    two forms produce different `ident` strings - so the same channel could
    end up in the list twice and its videos could be reposted twice. Resolving
    to the channel id makes both forms collapse onto one source.

    Uses the project's own yt-dlp invocation so it gets the browser cookies
    and the proof-of-origin token; a bare yt-dlp call cannot list these
    channels reliably.

    Returns None when the channel cannot be resolved (offline, renamed, or
    private) - the caller then falls back to the URL as given.
    """
    # An explicit /channel/UC... URL already IS the canonical id.
    m = re.search(r"youtube\.com/channel/(UC[A-Za-z0-9_-]{10,})", url)
    if m:
        return m.group(1), f"https://www.youtube.com/channel/{m.group(1)}"

    probe = url if "/shorts" in url else f"{url.rstrip('/')}/shorts"
    result = _run_ytdlp(
        ["--dump-single-json", "--flat-playlist", "--playlist-end", "1", probe],
        timeout=180,
    )
    if result.returncode != 0 or not (result.stdout or "").strip():
        return None
    try:
        # yt-dlp's stdout can start with a UTF-8 BOM, which json.loads rejects
        playlist = json.loads(result.stdout.lstrip("\ufeff").strip())
    except (json.JSONDecodeError, ValueError):
        return None
    # the channel id sits at the top level of the playlist object; the
    # per-entry records in --flat-playlist mode do not carry it
    channel_id = playlist.get("channel_id") or playlist.get("uploader_id")
    if not channel_id or not channel_id.startswith("UC"):
        return None
    return channel_id, f"https://www.youtube.com/channel/{channel_id}"


def _tab_suffix(url: str) -> str:
    """Which channel tab a source points at: /videos, /shorts or the root."""
    m = re.search(r"youtube\.com/(?:channel/[^/]+|@[^/]+)/(videos|shorts|streams|live)", url)
    return f"/{m.group(1)}" if m else ""


def prune_duplicate_youtube(sources: list[dict], state: dict) -> list[dict]:
    """Collapse YouTube sources that point at the same channel.

    A creator can be listed as @handle and as /channel/UC..., and those are
    the same channel. Left in place, the same videos get grabbed twice and
    can be posted twice. Resolves every YouTube source and keeps one entry
    per channel id.

    Canonicalising also changes each source's id, so the `seen` history is
    migrated onto the new ids - otherwise every already-posted video would
    look unseen again and get reposted.
    """
    resolved: dict[int, str | None] = {}
    for src in sources:
        if src.get("kind") != "youtube":
            continue
        found = resolve_youtube_channel(src.get("url", ""))
        resolved[id(src)] = found[0] if found else None
        if found:
            print(f"  resolved {src.get('ident')!r} -> {found[0]}")

    seen: dict = state.get("seen", {})
    by_channel: dict[str, dict] = {}
    keep: list[dict] = []
    id_map: dict[str, str] = {}   # old source id -> new source id

    for src in sources:
        if src.get("kind") != "youtube":
            keep.append(src)
            continue
        channel_id = resolved.get(id(src))
        if not channel_id:
            keep.append(src)  # could not resolve - leave it alone
            continue
        if channel_id in by_channel:
            winner = by_channel[channel_id]
            print(f"  dropping duplicate {src.get('ident')!r} "
                  f"(same channel as {winner.get('ident')!r})")
            continue
        old_id = src.get("id")
        new_id = hashlib.sha1(f"youtube:{channel_id}".encode()).hexdigest()[:8]
        if old_id and old_id != new_id:
            id_map[old_id] = new_id
        src["ident"] = channel_id
        src["id"] = new_id
        # keep the tab the source already points at - /videos and /shorts are
        # different content on the same channel
        tab = _tab_suffix(src.get("url", "")) or "/shorts"
        src["url"] = f"https://www.youtube.com/channel/{channel_id}{tab}"
        by_channel[channel_id] = src
        keep.append(src)

    if id_map:
        print(f"  migrating seen history for {len(id_map)} renamed source(s)")
        live_ids = {s.get("id") for s in keep}
        rebuilt: dict[str, list[str]] = {}
        for old_id, keys in seen.items():
            target = id_map.get(old_id, old_id)
            if target not in live_ids:
                continue  # orphaned by a dropped duplicate
            bucket = rebuilt.setdefault(target, [])
            for key in keys:
                if key not in bucket:
                    bucket.append(key)
        for source_id in live_ids:
            rebuilt.setdefault(source_id, [])
        for source_id, keys in rebuilt.items():
            rebuilt[source_id] = keys[-400:]
        state["seen"] = rebuilt

    return keep


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    url = sys.argv[1].strip()
    enabled = "--disable" not in sys.argv
    per_run = 2
    if "--per-run" in sys.argv:
        per_run = int(sys.argv[sys.argv.index("--per-run") + 1])
    # which channel tab to point at: /videos (long uploads) or /shorts
    tab = ""
    if "--tab" in sys.argv:
        tab = "/" + sys.argv[sys.argv.index("--tab") + 1].strip("/")
    # a compilation source posts one scene per cycle instead of whole videos
    split = "--split" in sys.argv
    split_max = 12
    if "--split-max" in sys.argv:
        split_max = int(sys.argv[sys.argv.index("--split-max") + 1])

    kind, ident = parse_source(url)
    if not kind:
        print(f"could not work out a source type from {url!r}")
        return 1

    if kind == "youtube":
        resolved = resolve_youtube_channel(url)
        if resolved:
            channel_id, channel_url = resolved
            print(f"resolved {url} -> {channel_id}")
            ident = channel_id
            tab = tab or _tab_suffix(url) or "/shorts"
            url = f"{channel_url}{tab}"

    sid = hashlib.sha1(f"{kind}:{ident}".encode()).hexdigest()[:8]
    state = json.loads(STATE.read_text(encoding="utf-8"))
    sources = state.setdefault("config", {}).setdefault("sources", [])

    entry = {
        "kind": kind, "url": url, "ident": ident,
        "enabled": enabled, "max_per_run": per_run,
        "min_score": 100, "edit": True,
    }
    if split:
        entry["split"] = True
        entry["split_max"] = split_max

    for existing in sources:
        if existing.get("id") == sid or existing.get("url") == url:
            existing.update(entry)
            if "--no-split" in sys.argv:
                existing.pop("split", None)
                existing.pop("split_max", None)
            print(f"updated existing source {existing.get('ident')!r} (id {sid})")
            break
    else:
        sources.append({**entry, "id": sid})
        print(f"added source {ident!r} (kind {kind}, id {sid})")

    print("pruning duplicate youtube sources...")
    sources = prune_duplicate_youtube(sources, state)
    state["config"]["sources"] = sources

    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")
    print(f"total sources now: {len(sources)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
