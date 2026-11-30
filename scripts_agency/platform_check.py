"""Compare the platform lists in the live state, config.json and the defaults."""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"


def live_state() -> dict:
    raw = subprocess.run(
        [GH, "api", f"repos/{REPO}/contents/repost_state.json?ref=master"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    ).stdout
    return json.loads(base64.b64decode(json.loads(raw)["content"]))


def main() -> int:
    from agency import repost

    live = live_state().get("config", {})
    local = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))

    print("=== agency defaults ===")
    print(f"  video_platforms: {repost._DEFAULTS['video_platforms']}")
    print(f"  image_platforms: {repost._DEFAULTS['image_platforms']}")

    print("\n=== live repost_state.json config ===")
    for key in ("mode", "enabled", "video_platforms", "image_platforms",
                "daily_cap", "min_post_gap_h", "post_gap_slack_min"):
        print(f"  {key}: {live.get(key)}")

    print("\n=== local config.json ===")
    for key in ("platforms", "seo"):
        value = local.get(key)
        if key == "seo" and isinstance(value, dict):
            value = {k: v for k, v in value.items() if "credit" in k or "show" in k}
        print(f"  {key}: {value}")
    print(f"  repost block: {local.get('repost')}")

    print("\n=== what the worker would use ===")
    merged = repost.normalize_config({**live})
    print(f"  video_platforms: {merged['video_platforms']}")
    print(f"  image_platforms: {merged['image_platforms']}")

    print("\n=== youtube poster requirements ===")
    import inspect
    from agency.poster import youtube as yt
    print(inspect.getsource(yt.YouTubePoster.check_ready)[:1200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
