"""Wait out the cron-job.org API rate limit, then run a command.

The free plan allows 100 API requests a day. Bursting past that returns
HTTP 429 until the window rolls over. This waits for the limit to clear
and then runs the given script.

Usage:
    python scripts_agency/retry_after_limit.py scripts_agency/swap_trigger_token.py
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalize_trigger import cron_api, read_secret  # noqa: E402

SCRIPT = sys.argv[1] if len(sys.argv) > 1 else "scripts_agency/swap_trigger_token.py"
MAX_WAIT_MIN = int(sys.argv[2]) if len(sys.argv) > 2 else 60


def wait_for_quota() -> bool:
    api_key = read_secret("cronjob_api_key")
    if not api_key:
        print("no api key - cannot probe the quota")
        return True
    deadline = time.time() + MAX_WAIT_MIN * 60
    while time.time() < deadline:
        status, _ = cron_api("GET", "/jobs", api_key)
        if status != 429:
            print(f"quota available (HTTP {status})")
            return True
        print(f"429 - waiting 120s ({MAX_WAIT_MIN} min budget)")
        time.sleep(120)
    print("gave up waiting for the quota")
    return False


if not wait_for_quota():
    raise SystemExit(1)

print(f"\n=== running {SCRIPT} ===")
raise SystemExit(subprocess.run([sys.executable, str(ROOT / SCRIPT)],
                                cwd=ROOT).returncode)
