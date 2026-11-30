"""Read the PAT out of a cron-job.org job and report what it can do.

The job definition stores the Authorization header in plain text, so the
cron-job.org API key is enough to read the PAT back out - no need to ask
the user to paste it.

Usage:
    python scripts_agency/cronjob_token.py            # inspect every job
    python scripts_agency/cronjob_token.py --pat      # print the PAT
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from finalize_trigger import cron_api, read_secret  # noqa: E402

api_key = read_secret("cronjob_api_key")
if not api_key:
    print("no api key")
    raise SystemExit(1)

status, body = cron_api("GET", "/jobs", api_key)
jobs = body.get("jobs", []) if isinstance(body, dict) else []

tokens: dict[str, list[str]] = {}
for job in jobs:
    dstatus, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
    details = (dbody or {}).get("jobDetails") if isinstance(dbody, dict) else None
    if not details:
        continue
    auth = (details.get("extendedData", {}).get("headers", {}) or {}).get(
        "Authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if token:
        tokens.setdefault(token, []).append(job.get("title", ""))

print(f"{len(tokens)} distinct token(s) across {len(jobs)} job(s)\n")
for token, titles in tokens.items():
    print(f"token {token[:16]}...{token[-4:]}  ({len(token)} chars)")
    print(f"  used by: {', '.join(titles)}")

    req = urllib.request.Request("https://api.github.com/user",
                                 headers={"Authorization": f"Bearer {token}",
                                          "Accept": "application/vnd.github+json",
                                          "User-Agent": "rgclipzah-check"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            print(f"  valid: yes  login={data.get('login')} "
                  f"type={data.get('type')}")
            print("  --- response headers (looking for an expiry hint) ---")
            for name, value in resp.headers.items():
                low = name.lower()
                if any(word in low for word in
                       ("scope", "expir", "token", "oauth", "auth")):
                    print(f"    {name}: {value}")
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", "replace")[:200]
        print(f"  valid: NO  HTTP {exc.code} {body_text}")
    except Exception as exc:  # noqa: BLE001
        print(f"  valid: unknown  {exc!r}")
    print()

if "--pat" in sys.argv and tokens:
    print("=== PAT ===")
    for token in tokens:
        print(token)
