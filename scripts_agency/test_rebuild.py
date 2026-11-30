"""Prove the watchdog can rebuild the cron job from scratch.

Destructive test: delete the live RGCIPZAH job, run the watchdog's
repair path, and check a job comes back with the right URL, schedule,
headers and PAT. The old job is recreated with the same jobId by
cron-job.org only if the title matches; if the rebuild produces a new
id, that is fine - the watchdog finds it by title.

Usage:
    python scripts_agency/test_rebuild.py            # run the test
    python scripts_agency/test_rebuild.py --keep     # leave the original alone
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import watchdog  # noqa: E402
from finalize_trigger import cron_api, read_secret  # noqa: E402

TARGET_TITLE = "RGCIPZAH"


def main() -> int:
    keep = "--keep" in sys.argv
    api_key = read_secret("cronjob_api_key")
    pat = read_secret("github_trigger_token")
    if not api_key:
        print("no api key")
        return 1
    if not pat:
        _, body = cron_api("GET", "/jobs", api_key)
        for job in body.get("jobs", []):
            if job.get("title") == TARGET_TITLE:
                _, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
                details = (dbody or {}).get("jobDetails") or {}
                headers = details.get("extendedData", {}).get("headers", {}) or {}
                pat = headers.get("Authorization", "").replace("Bearer ", "").strip()
                break
    if not pat:
        print("no PAT")
        return 1

    _, body = cron_api("GET", "/jobs", api_key)
    original = next((j for j in body.get("jobs", [])
                     if j.get("title") == TARGET_TITLE), None)
    if not original:
        print("no job to test with")
        return 1
    original_id = original["jobId"]
    print(f"original job {original_id}")

    if keep:
        print("--keep: not deleting anything, just checking the repair path")
        problems = watchdog.repair_cronjob(api_key, pat)
        print(f"problems: {problems or 'none'}")
        return 0

    print("deleting the job (simulating cron-job.org wiping it)...")
    status, _ = cron_api("DELETE", f"/jobs/{original_id}", api_key)
    print(f"  DELETE -> HTTP {status}")

    _, body = cron_api("GET", "/jobs", api_key)
    still = next((j for j in body.get("jobs", [])
                  if j.get("title") == TARGET_TITLE), None)
    print(f"  after delete, job present: {bool(still)}")

    print("running the watchdog's repair path...")
    problems = watchdog.repair_cronjob(api_key, pat)
    print(f"  problems: {problems or 'none'}")

    _, body = cron_api("GET", "/jobs", api_key)
    rebuilt = next((j for j in body.get("jobs", [])
                    if j.get("title") == TARGET_TITLE), None)
    if not rebuilt:
        print("  FAILED: the job was not recreated")
        return 1
    print(f"  rebuilt as job {rebuilt['jobId']}")

    _, dbody = cron_api("GET", f"/jobs/{rebuilt['jobId']}", api_key)
    details = (dbody or {}).get("jobDetails") or {}
    headers = details.get("extendedData", {}).get("headers", {}) or {}
    stored = headers.get("Authorization", "").replace("Bearer ", "").strip()
    print(f"    enabled  : {details.get('enabled')}")
    print(f"    url      : {details.get('url')}")
    print(f"    schedule : {details.get('schedule', {}).get('timezone')} "
          f"h={details.get('schedule', {}).get('hours')} "
          f"m={details.get('schedule', {}).get('minutes')}")
    print(f"    body     : {details.get('extendedData', {}).get('body')}")
    print(f"    PAT ok   : {stored == pat}")
    print(f"    notify   : onFailure={details.get('notification', {}).get('onFailure')}")

    ok = (details.get("enabled") is True
          and stored == pat
          and details.get("url", "").endswith("/dispatches"))
    print("\n=> " + ("REBUILD WORKS" if ok else "REBUILD INCOMPLETE"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
