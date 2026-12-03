"""Queue one video by URL for the next 48-hour slot.

The entry lands in repost_state.json (pending_posts), which the loop commits
after every run. The next due cycle downloads the clip, renders the branded
edit and publishes it to the given platforms - ahead of the grab list.

The clip waits for the normal post gap: queued means "next slot", not "now".

Usage:
    python scripts_agency/queue_pending.py https://www.youtube.com/shorts/xxxx
    python scripts_agency/queue_pending.py <url> --platforms youtube,instagram,facebook
    python scripts_agency/queue_pending.py <url> --hook "The most disturbing plot twist 🤯"
    python scripts_agency/queue_pending.py --clear
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import set_live_config  # noqa: E402

DEFAULT_PLATFORMS = ["youtube", "instagram", "facebook"]


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] in ("--clear", "-c"):
        sys.argv = ["set_live_config.py", "pending_posts", "[]"]
        return set_live_config.main()

    url = next((a for a in args if not a.startswith("-")), "")
    if not url:
        print(__doc__)
        return 1
    platforms = list(DEFAULT_PLATFORMS)
    hook = ""
    if "--platforms" in args:
        platforms = [p.strip() for p in args[args.index("--platforms") + 1].split(",") if p.strip()]
    if "--hook" in args:
        hook = args[args.index("--hook") + 1].strip()

    entry = {"url": url, "platforms": platforms}
    if hook:
        entry["hook"] = hook
    sys.argv = ["set_live_config.py", "pending_posts", json.dumps([entry])]
    print(f"queueing: {json.dumps(entry, ensure_ascii=False)}")
    return set_live_config.main()


if __name__ == "__main__":
    raise SystemExit(main())
