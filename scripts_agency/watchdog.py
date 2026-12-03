"""Watch the feed from inside GitHub Actions and repair it.

A feed that has to survive with nobody watching it needs three things:

  1. a post to have happened recently
  2. something to restart the pipeline when (1) is false
  3. somebody to be told when (1) stays false

The watchdog does all three:

  * reads repost_state.json for the last successful post
  * dispatches the repost workflow when the feed is late
  * opens (and closes) a GitHub issue when the feed stays silent. The repo
    owner gets an email for a new issue, so a dead feed is not silent even
    if every other alarm fails
  * re-enables the cron-job.org job if it was auto-disabled after 25
    consecutive failures (cron-job.org disables a job on its own after that
    many, and a dead PAT looks exactly like a transient error)

Stdlib only, so it runs before anything is installed.

Environment:
    GH_TOKEN        GitHub token with actions:write and issues:write
    GH_REPO         owner/repo
    CRONJOB_API_KEY optional cron-job.org API key, for the re-enable step
    WATCHDOG_STALL_H  silence that counts as late (default 50)
    WATCHDOG_DEAD_H   silence that counts as dead (default 60)
"""
from __future__ import annotations

import datetime
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "repost_state.json"

API = "https://api.github.com"
CRON_API = "https://api.cron-job.org"

# The feed posts once every 48 hours, so "late" cannot mean "three hours of
# silence" any more - the thresholds sit above one full cadence (48h) plus
# the 15-minute tolerance band, otherwise the watchdog would call a healthy
# feed dead and keep re-triggering it.
STALL_HOURS = float(os.environ.get("WATCHDOG_STALL_H", "50"))
DEAD_HOURS = float(os.environ.get("WATCHDOG_DEAD_H", "60"))
ISSUE_TITLE = "repost feed stalled"
ISSUE_LABEL = "watchdog"

LOOP_WORKFLOW = os.environ.get("WATCHDOG_WORKFLOW", "loop.yml")
BRANCH = os.environ.get("WATCHDOG_BRANCH", "master")
CRONJOB_TITLE = os.environ.get("CRONJOB_TITLE", "RGCIPZAH")
# The PAT stored inside the cron-job.org job. cron-job.org reads it from
# its own job definition, so it never expires on GitHub's side - but a
# PAT with a 30-day expiry DOES die, and when it does the job starts
# failing. If the watchdog has the same PAT it can rebuild the job with a
# fresh one instead of letting the feed go quiet.
#
# Named TRIGGER_PAT, not GITHUB_*: GitHub refuses to create a secret
# whose name starts with GITHUB_.
CRONJOB_PAT = os.environ.get("TRIGGER_PAT", "").strip()


# ----------------------------------------------------------------- helpers

def api(method: str, path: str, token: str, payload: dict | None = None):
    """Call a JSON API. Returns (status, parsed_body_or_text)."""
    url = path if path.startswith("http") else API + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah-watchdog")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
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


def last_post(state: dict) -> datetime.datetime | None:
    """When a post last went out - newest instant, not newest string."""
    best: datetime.datetime | None = None
    for item in state.get("items", []):
        if item.get("status") != "posted":
            continue
        raw = item.get("at") or ""
        if not raw:
            continue
        try:
            when = datetime.datetime.fromisoformat(raw)
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.astimezone()
        if best is None or when > best:
            best = when
    return best


# ----------------------------------------------------------------- actions

def dispatch_loop(repo: str, token: str) -> bool:
    """Kick the repost workflow. Returns True when a run was queued."""
    status, body = api(
        "POST",
        f"/repos/{repo}/actions/workflows/{LOOP_WORKFLOW}/dispatches",
        token,
        {"ref": BRANCH},
    )
    ok = status in (204, 201, 200)
    print(f"  dispatch loop: HTTP {status} {'queued' if ok else body}")
    return ok


def find_issue(repo: str, token: str) -> int | None:
    status, body = api(
        "GET", f"/repos/{repo}/issues?state=open&per_page=100", token)
    if status != 200 or not isinstance(body, list):
        print(f"  cannot list issues: HTTP {status} {body}")
        return None
    for issue in body:
        if issue.get("title") == ISSUE_TITLE and "pull_request" not in issue:
            return int(issue["number"])
    return None


def raise_issue(repo: str, token: str, since: str, detail: str) -> None:
    existing = find_issue(repo, token)
    body_text = (
        "The repost loop has not published anything since "
        f"**{since}**.\n\n"
        f"{detail}\n\n"
        "What to check, in order:\n"
        "1. the cron-job.org job - a dead PAT makes it fail, and it "
        "auto-disables the job after 25 failures\n"
        "2. the last workflow run - https://github.com/"
        f"{repo}/actions\n"
        "3. the platform tokens - the YouTube refresh token, the Instagram "
        "token and the Facebook page token\n\n"
        "_This issue closes itself automatically once the feed comes back._"
    )
    if existing:
        status, body = api(
            "PATCH", f"/repos/{repo}/issues/{existing}", token,
            {"body": body_text})
        print(f"  updated issue #{existing}: HTTP {status}")
        return
    status, body = api(
        "POST", f"/repos/{repo}/issues", token,
        {"title": ISSUE_TITLE, "body": body_text})
    print(f"  opened issue: HTTP {status} {body if status >= 300 else ''}")


def close_issue(repo: str, token: str) -> None:
    existing = find_issue(repo, token)
    if not existing:
        return
    status, _ = api(
        "PATCH", f"/repos/{repo}/issues/{existing}", token,
        {"state": "closed",
         "body": "The feed came back - the watchdog closed this."})
    print(f"  closed issue #{existing}: HTTP {status}")


def repair_cronjob(api_key: str, pat: str) -> list[str]:
    """Make sure the cron-job.org job exists, is enabled and is not failing.

    cron-job.org switches a job off after 25 consecutive failures. A PAT
    that expired is the most likely cause and it is invisible until the
    feed stops entirely.

    When the watchdog holds a PAT (TRIGGER_PAT), it also keeps the job's
    stored Authorization header in sync with it. That is what makes a
    token swap self-healing: change the repo secret and the next watchdog
    run pushes the new token into the cron job - no console login needed.

    Returns a list of problems found (empty when the job is healthy).
    """
    sys.path.insert(0, str(ROOT / "scripts_agency"))
    try:
        from cronjob_setup import api as cron_api, find_job, job_definition
    except Exception as exc:  # noqa: BLE001
        print(f"  cron-job.org client unavailable: {exc!r}")
        return []

    problems: list[str] = []
    job_id, _ = find_job(api_key)

    if not job_id:
        if not pat:
            problems.append("the cron-job.org job is missing and there is no "
                            "TRIGGER_PAT to rebuild it with")
        else:
            status, body = cron_api("PUT", "/jobs", api_key, {"job": job_definition(pat)})
            print(f"  cron-job.org job was missing - created (HTTP {status})")
            if status not in (200, 201):
                problems.append(f"could not recreate the cron-job.org job: HTTP {status}")
        return problems

    status, body = cron_api("GET", f"/jobs/{job_id}", api_key)
    details = (body or {}).get("jobDetails") if isinstance(body, dict) else None

    if details and not details.get("enabled", True):
        if pat:
            status, body = cron_api("PATCH", f"/jobs/{job_id}", api_key,
                                    {"job": job_definition(pat)})
            print(f"  cron-job.org job {job_id} was disabled - rebuilt (HTTP {status})")
            if status not in (200, 201):
                problems.append(f"could not re-enable the cron-job.org job: HTTP {status}")
        else:
            problems.append("the cron-job.org job is disabled and there is no "
                            "TRIGGER_PAT to rebuild it with")
    else:
        print(f"  cron-job.org job {job_id} is enabled")

    # Keep the PAT inside the job in sync with the one the watchdog holds.
    # A stale PAT there is exactly what kills the feed.
    if details and pat:
        headers = (details.get("extendedData", {}) or {}).get("headers", {}) or {}
        current = headers.get("Authorization", "").replace("Bearer ", "").strip()
        if current != pat:
            status, body = cron_api(
                "PATCH", f"/jobs/{job_id}", api_key,
                {"job": {"extendedData": {
                    "headers": {
                        "Authorization": f"Bearer {pat}",
                        "Accept": "application/vnd.github+json",
                        "Content-Type": "application/json",
                    },
                    "body": json.dumps({"ref": BRANCH}),
                }}},
            )
            print(f"  cron-job.org job {job_id}: PAT updated (HTTP {status})")
            if status not in (200, 201):
                problems.append(f"could not update the PAT in the cron job: HTTP {status}")

    # a run of failures means the PAT inside the job is dead
    hstatus, hbody = cron_api("GET", f"/jobs/{job_id}/history", api_key)
    if hstatus == 200 and isinstance(hbody, dict):
        history = hbody.get("history", [])[-5:]
        bad = [h for h in history
               if h.get("status") not in (200, "200", "success", "ok")
               and (h.get("httpStatus") or 0) >= 400]
        if len(bad) == len(history) and history:
            problems.append(
                f"the last {len(history)} cron-job.org runs all failed "
                f"(HTTP {bad[-1].get('httpStatus')}) - the GitHub PAT inside "
                "the job is probably expired")
    return problems


# ----------------------------------------------------------------- main

def main() -> int:
    repo = os.environ.get("GH_REPO", "ryantheeditor28-ops/rgclipzah-loop")
    token = os.environ.get("GH_TOKEN", "").strip()
    api_key = os.environ.get("CRONJOB_API_KEY", "").strip()
    pat = os.environ.get("TRIGGER_PAT", "").strip()

    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        state = {}

    if not state.get("config", {}).get("enabled", True):
        print("engine disabled in repost_state.json - nothing to watch")
        return 0

    last = last_post(state)
    now = datetime.datetime.now(datetime.timezone.utc)
    if last is None:
        silence_h = 0.0
        since = "never"
    else:
        silence_h = (now - last).total_seconds() / 3600.0
        since = f"{last.astimezone(datetime.timezone.utc):%Y-%m-%d %H:%M} UTC"

    print(f"last post: {since}  ({silence_h:.2f}h ago)")
    print(f"stall threshold {STALL_HOURS}h, dead threshold {DEAD_HOURS}h")

    problems: list[str] = []
    if api_key and silence_h >= STALL_HOURS:
        # Only touch the cron-job.org API when the feed is actually late.
        # The free plan allows only 100 API requests a day, and this
        # watchdog runs hourly - checking every time would eat the whole
        # quota and lock out the self-repair. cron-job.org's own failure
        # email covers the "job is failing but the feed is still moving"
        # case, so we only need the API when something is wrong.
        problems = repair_cronjob(api_key, pat)
    elif api_key:
        print("  feed is on time - not touching the cron-job.org API "
              "(daily quota)")
    else:
        print("  no CRONJOB_API_KEY - skipping the cron-job.org check")

    if not token:
        print("  no GH_TOKEN - cannot dispatch or file an issue")
        return 0

    if silence_h >= DEAD_HOURS:
        detail = (f"The watchdog has seen {silence_h:.1f} hours of silence. "
                  "The external trigger is probably dead or the workflow is "
                  "failing on every platform.")
        print("feed is DEAD - raising an issue")
        raise_issue(repo, token, since, detail + _extra(problems))
        dispatch_loop(repo, token)
        return 0

    if problems:
        detail = "The trigger is in trouble even though the feed is still moving."
        print("trigger problems found - raising an issue")
        raise_issue(repo, token, since, detail + _extra(problems))
        return 0

    if silence_h >= STALL_HOURS:
        print("feed is LATE - dispatching the loop")
        dispatch_loop(repo, token)
        return 0

    print("feed is healthy")
    close_issue(repo, token)
    return 0


def _extra(problems: list[str]) -> str:
    if not problems:
        return ""
    return "\n\nAlso:\n" + "\n".join(f"* {p}" for p in problems)



if __name__ == "__main__":
    sys.exit(main())
