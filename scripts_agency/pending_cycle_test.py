"""Offline test of the queued one-off inside a full cycle.

Runs the pending-post path against a COPY of the live state (no upload, the
live state file is never touched) and prints what the cycle would do:

    python scripts_agency/pending_cycle_test.py
"""
from __future__ import annotations

import copy
import datetime
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agency import repost  # noqa: E402

URL = "https://www.youtube.com/shorts/sJ_smuC5JrU"
HOOK = "The most disturbing plot twist in traffic stop history \U0001F92F"

tmpdir = Path(tempfile.mkdtemp(prefix="rgclipzah-pending-"))
state_path = tmpdir / "repost_state.json"
shutil.copy2(ROOT / "repost_state.json", state_path)

state = json.loads(state_path.read_text(encoding="utf-8"))
cfg = state["config"]
cfg["pending_posts"] = [{"url": URL,
                         "platforms": ["youtube", "instagram", "facebook"],
                         "hook": HOOK}]
cfg["mode"] = "auto"
# pretend the last post was 48h ago so the throttle lets the cycle through
old = datetime.datetime.now().astimezone() - datetime.timedelta(hours=48.5)
state["items"] = [it for it in state.get("items", [])
                  if it.get("status") != "posted"]
state["items"].append({"key": "youtube:old", "kind": "video", "status": "posted",
                        "at": old.isoformat(timespec="seconds")})
state_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

repost.STATE_PATH = state_path
repost._post_now = lambda meta, cfg: [  # type: ignore[assignment]
    {"platform": p, "ok": True, "url": "(test - not uploaded)"} for p in meta["posts"]]

res = repost.run_cycle(max_items=1)
print("result:", json.dumps(res, indent=2, ensure_ascii=False))

after = json.loads(state_path.read_text(encoding="utf-8"))
print("pending_posts left:", json.dumps(after["config"].get("pending_posts"), ensure_ascii=False))
print("last run:", after["runs"][-1] if after.get("runs") else None)
print("last item:", json.dumps(after["items"][-1], indent=2, ensure_ascii=False))
shutil.rmtree(tmpdir, ignore_errors=True)
