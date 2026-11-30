"""Change a setting in the LIVE repost state, safely.

The loop commits repost_state.json after every run, so editing it by hand
is a race. This helper:

  * waits until no workflow run is in progress
  * pulls the newest state from the remote
  * changes one key
  * pushes, and retries if the runner committed in the meantime

Usage:
    python scripts_agency/set_live_config.py video_platforms youtube,instagram,facebook
    python scripts_agency/set_live_config.py min_post_gap_h 2
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "repost_state.json"
GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"


def gh(args: list[str]) -> str:
    return subprocess.run([GH, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=300).stdout


def runs_in_progress() -> list[str]:
    out = gh(["run", "list", "--repo", REPO, "--limit", "10",
              "--json", "databaseId,status,workflowName"])
    try:
        runs = json.loads(out or "[]")
    except json.JSONDecodeError:
        return []
    return [str(r["databaseId"]) for r in runs
            if r.get("status") in ("in_progress", "queued", "waiting", "pending")]


def wait_for_quiet(minutes: int = 5) -> None:
    deadline = time.time() + minutes * 60
    while time.time() < deadline:
        busy = runs_in_progress()
        if not busy:
            print("no run in progress")
            return
        print(f"run(s) in progress: {busy} - waiting")
        time.sleep(20)
    print("gave up waiting for a quiet moment - continuing anyway")


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    key = sys.argv[1].strip()
    raw_value = sys.argv[2].strip()

    if raw_value.startswith("["):
        value = json.loads(raw_value)
    elif "," in raw_value:
        value = [part.strip() for part in raw_value.split(",") if part.strip()]
    elif raw_value.lower() in ("true", "false"):
        value = raw_value.lower() == "true"
    elif raw_value.lstrip("-").isdigit():
        value = int(raw_value)
    else:
        value = raw_value

    wait_for_quiet()

    # Work in a throwaway clone. The loop commits repost_state.json after
    # every run, so the remote branch moves constantly; editing in place
    # would either race it or need a rebase that conflicts on the very file
    # being changed.
    work = Path(tempfile.mkdtemp(prefix="rgclipzah-cfg-"))
    try:
        remote = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT,
                                capture_output=True, text=True, timeout=60).stdout.strip()
        subprocess.run(["git", "clone", "--depth", "1", remote, str(work)],
                       capture_output=True, text=True, timeout=600)
        subprocess.run(["git", "config", "user.name", "rgclipzah-config"], cwd=work,
                       capture_output=True, text=True, timeout=60)
        subprocess.run(["git", "config", "user.email", "config@rgclipzah.local"], cwd=work,
                       capture_output=True, text=True, timeout=60)

        state_path = work / "repost_state.json"
        for attempt in range(1, 6):
            subprocess.run(["git", "fetch", "origin", "master"], cwd=work,
                           capture_output=True, text=True, timeout=300)
            subprocess.run(["git", "checkout", "-B", "master", "origin/master"], cwd=work,
                           capture_output=True, text=True, timeout=180)
            state = json.loads(state_path.read_text(encoding="utf-8"))
            before = state.get("config", {}).get(key)
            state.setdefault("config", {})[key] = value
            state_path.write_text(json.dumps(state, indent=1), encoding="utf-8")
            print(f"attempt {attempt}: {key} {before!r} -> {value!r}")

            subprocess.run(["git", "add", "repost_state.json"], cwd=work,
                           capture_output=True, text=True, timeout=120)
            subprocess.run(["git", "commit", "-m", f"config: set {key}"], cwd=work,
                           capture_output=True, text=True, timeout=180)
            result = subprocess.run(["git", "push", "origin", "master"], cwd=work,
                                    capture_output=True, text=True, timeout=300)
            if result.returncode == 0:
                sha = gh(["api", f"repos/{REPO}/commits/master", "--jq", ".sha"]).strip()
                print(f"pushed - master is now {sha}")
                return 0
            print(f"  push failed: {result.stderr.strip()[:200]}")
            time.sleep(10)

        print("could not push after 5 attempts")
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
