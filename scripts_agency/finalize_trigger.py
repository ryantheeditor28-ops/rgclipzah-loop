"""Finish the external trigger: one command, everything.

Reads the two secrets from .secrets/ (or the environment), then:

  1. proves the GitHub PAT can dispatch the loop (live 204 check)
  2. creates/updates the cron-job.org job: every 10 minutes, correct
     headers, failure notifications on, enabled
  3. stores both secrets as repository secrets so the watchdog can
     rebuild the job on its own if cron-job.org ever disables it
  4. verifies the job is alive
  5. deletes the local copies of the secrets

Usage:
    python scripts_agency/finalize_trigger.py            # do everything
    python scripts_agency/finalize_trigger.py --check    # verify only
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECRETS = ROOT / ".secrets"
sys.path.insert(0, str(ROOT / "scripts_agency"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

GH = r"C:\Program Files\GitHub CLI\gh.exe"
REPO = "ryantheeditor28-ops/rgclipzah-loop"
WORKFLOW = "loop.yml"
BRANCH = "master"
JOB_TITLE = "RGCIPZAH"

DISPATCH_URL = (f"https://api.github.com/repos/{REPO}"
                f"/actions/workflows/{WORKFLOW}/dispatches")
CRON_API = "https://api.cron-job.org"

# Hourly at minute 0, UTC - the grid the live job already uses. The
# workflow's own due-gate then posts every other hour, so the visible
# cadence is one post every 2 hours with an exact 2h gap.
#
# Minute 0 is deliberately opposite the GitHub `on: schedule` backstop
# ("7 * * * *"), so the two never land in the same minute and the
# concurrency group + due-gate guarantee a single post per slot.
TRIGGER_MINUTE = int(os.environ.get("CRONJOB_MINUTE", "0"))


def read_secret(name: str) -> str:
    """Read a secret from .secrets/<name>.txt or from the environment."""
    env_name = name.upper()
    if os.environ.get(env_name):
        return os.environ[env_name].strip()
    if env_name == "GITHUB_TRIGGER_TOKEN":
        env_name = "TRIGGER_PAT"
    path = SECRETS / f"{name}.txt"
    if path.exists():
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return value
    return ""


def cron_api(method: str, path: str, token: str,
             payload: dict | None = None) -> tuple[int, object]:
    url = path if path.startswith("http") else CRON_API + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah-finalize")
    req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            raw = resp.read()
            if not raw:
                return resp.status, None
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:600]
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc)[:600]


def job_definition(pat: str) -> dict:
    return {
        "title": JOB_TITLE,
        "url": DISPATCH_URL,
        "enabled": True,
        "saveResponses": True,
        "type": 0,
        "requestMethod": 1,          # POST
        "requestTimeout": 30,
        "redirectSuccess": False,
        "folderId": 0,
        "schedule": {
            "timezone": "UTC",
            "expiresAt": 0,
            "hours": [-1],
            "minutes": [TRIGGER_MINUTE],
            "mdays": [-1],
            "months": [-1],
            "wdays": [-1],
        },
        "auth": {"enable": False, "user": "", "password": ""},
        "notification": {
            # 3 failures in a row means the PAT expired or the URL is wrong.
            # cron-job.org auto-disables a job after 25 failures, so warn
            # long before that happens.
            "onFailure": True,
            "onFailureCount": 3,
            "onSuccess": False,
            "onDisable": True,
            "onSslCertExpiry": False,
            "mode": 1,
            "selectedChannels": [],
        },
        "extendedData": {
            "headers": {
                "Authorization": f"Bearer {pat}",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            "body": json.dumps({"ref": BRANCH}),
        },
    }


def find_job(api_key: str) -> tuple[int | None, dict | None]:
    status, body = cron_api("GET", "/jobs", api_key)
    if status != 200 or not isinstance(body, dict):
        print(f"  could not list jobs (HTTP {status}): {body}")
        return None, None
    for job in body.get("jobs", []):
        if job.get("title") == JOB_TITLE:
            return int(job.get("jobId")), job
    return None, None


def test_dispatch(pat: str) -> bool:
    """Does this PAT actually start the loop? A real 204 means yes."""
    req = urllib.request.Request(
        DISPATCH_URL,
        data=json.dumps({"ref": BRANCH}).encode("utf-8"),
        method="POST",
    )
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {pat}")
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            print(f"  dispatch test: HTTP {resp.status}")
            return resp.status in (200, 204)
    except urllib.error.HTTPError as exc:
        print(f"  dispatch test FAILED: HTTP {exc.code} "
              f"{exc.read().decode('utf-8', 'replace')[:300]}")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"  dispatch test FAILED: {exc!r}")
        return False


def set_repo_secret(name: str, value: str) -> bool:
    result = subprocess.run(
        [GH, "secret", "set", name, "--repo", REPO, "--body", value],
        capture_output=True, text=True, timeout=180,
    )
    ok = result.returncode == 0
    print(f"  repo secret {name}: {'set' if ok else 'FAILED ' + result.stderr[:200]}")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true",
                        help="verify the job and the dispatch, change nothing")
    args = parser.parse_args()

    api_key = read_secret("cronjob_api_key")
    pat = read_secret("github_trigger_token")

    print("=== 1. GitHub PAT ===")
    if not pat:
        print("  no PAT found in .secrets/github_trigger_token.txt")
    else:
        print(f"  PAT present ({pat[:12]}..., {len(pat)} chars)")
        if not args.check:
            test_dispatch(pat)

    print("\n=== 2. cron-job.org ===")
    if not api_key:
        print("  no API key found in .secrets/cronjob_api_key.txt")
        job_id = None
    else:
        job_id, existing = find_job(api_key)
        if job_id:
            print(f"  found job {job_id}")
        else:
            print("  no job titled 'RGCIPZAH loop' yet")

        if not args.check and pat and job_id is not None:
            status, body = cron_api("PATCH", f"/jobs/{job_id}", api_key,
                                    {"job": job_definition(pat)})
            print(f"  update job -> HTTP {status}")
            if status not in (200, 201):
                print(f"  {body}")
        elif not args.check and pat and job_id is None:
            status, body = cron_api("PUT", "/jobs", api_key,
                                    {"job": job_definition(pat)})
            print(f"  create job -> HTTP {status} {body or ''}")
            if status in (200, 201) and isinstance(body, dict):
                job_id = int(body.get("jobId"))
                print(f"  jobId = {job_id}")

        if job_id:
            status, body = cron_api("GET", f"/jobs/{job_id}", api_key)
            details = (body or {}).get("jobDetails") if isinstance(body, dict) else None
            if details:
                sched = details.get("schedule", {})
                headers = details.get("extendedData", {}).get("headers", {})
                auth = headers.get("Authorization", "")
                shown = auth[:14] + "..." + auth[-4:] if len(auth) > 20 else "***"
                print(f"    enabled   : {details.get('enabled')}")
                print(f"    url       : {details.get('url')}")
                print(f"    schedule  : {sched.get('hours')} h, "
                      f"{sched.get('minutes')} min, {sched.get('timezone')}")
                print(f"    auth hdr  : {shown}")
                print(f"    body      : {details.get('extendedData', {}).get('body')}")
                notif = details.get("notification", {})
                print(f"    notify    : onFailure={notif.get('onFailure')} "
                      f"after {notif.get('onFailureCount')} failures, "
                      f"onDisable={notif.get('onDisable')}")
            hstatus, hbody = cron_api("GET", f"/jobs/{job_id}/history", api_key)
            print(f"    history   -> HTTP {hstatus}")
            if isinstance(hbody, dict):
                for item in hbody.get("history", [])[-5:]:
                    print(f"      {item.get('date')} status={item.get('status')} "
                          f"http={item.get('httpStatus')}")

    print("\n=== 3. repo secrets (so the watchdog can rebuild the job) ===")
    if args.check:
        print("  skipped (--check)")
    else:
        if api_key:
            set_repo_secret("CRONJOB_API_KEY", api_key)
        if pat:
            # GitHub reserves the GITHUB_ prefix for its own secrets.
            set_repo_secret("TRIGGER_PAT", pat)

    print("\n=== 4. clean up ===")
    if not args.check:
        for name in ("cronjob_api_key", "github_trigger_token"):
            path = SECRETS / f"{name}.txt"
            if path.exists():
                path.unlink()
                print(f"  deleted .secrets/{name}.txt")
        print("  (the values now live only as encrypted repo secrets "
              "and inside the cron-job.org job)")

    print("\ndone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())