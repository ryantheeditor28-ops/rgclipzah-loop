"""Report everything GitHub says about the PAT stored in the cron job.

Checks:
  * is the token still accepted
  * what permissions it actually has (via a probe)
  * the OAuth scope headers, which for a classic PAT name the expiry window

Usage:
    python scripts_agency/pat_report.py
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

TARGET_TITLE = "RGCIPZAH"
REPO = "ryantheeditor28-ops/rgclipzah-loop"


def get_pat() -> str:
    pat = read_secret("github_trigger_token")
    if pat:
        return pat
    api_key = read_secret("cronjob_api_key")
    status, body = cron_api("GET", "/jobs", api_key)
    for job in body.get("jobs", []):
        if job.get("title") != TARGET_TITLE:
            continue
        _, dbody = cron_api("GET", f"/jobs/{job['jobId']}", api_key)
        details = (dbody or {}).get("jobDetails") if isinstance(dbody, dict) else None
        if details:
            headers = details.get("extendedData", {}).get("headers", {}) or {}
            return headers.get("Authorization", "").replace("Bearer ", "").strip()
    return ""


def probe(pat: str, url: str, method: str = "GET",
          payload: dict | None = None) -> tuple[int, str, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {pat}")
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "rgclipzah")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc), {}


def main() -> int:
    pat = get_pat()
    if not pat:
        print("no PAT found")
        return 1
    print(f"PAT {pat[:14]}...{pat[-4:]} ({len(pat)} chars)")
    print(f"prefix: {pat.split('_')[0]}_{pat.split('_')[1] if '_' in pat else ''}\n")

    print("=== /user ===")
    status, body, headers = probe(pat, "https://api.github.com/user")
    print(f"HTTP {status}")
    for name, value in headers.items():
        low = name.lower()
        if any(word in low for word in ("scope", "expir", "token", "oauth", "auth",
                                        "github-media", "api-version")):
            print(f"  {name}: {value}")
    if status == 200:
        data = json.loads(body)
        print(f"  login: {data.get('login')}  type: {data.get('type')}")

    print("\n=== can it dispatch the loop? ===")
    status, body, _ = probe(
        pat,
        f"https://api.github.com/repos/{REPO}/actions/workflows/loop.yml/dispatches",
        method="POST",
        payload={"ref": "master"},
    )
    print(f"HTTP {status} {'(204 = accepted, a run was started)' if status == 204 else body[:200]}")

    print("\n=== can it read/write repo contents? (would mean it is too broad) ===")
    status, body, _ = probe(pat, f"https://api.github.com/repos/{REPO}")
    print(f"GET /repos/{REPO} -> HTTP {status}")
    if status == 200:
        data = json.loads(body)
        perms = data.get("permissions", {})
        print(f"  permissions: {json.dumps(perms)}")

    print("\n=== is it a fine-grained PAT? ===")
    # Fine-grained PATs start with github_pat_ and report no OAuth scopes.
    # Classic PATs start with ghp_ / gho_ and report X-OAuth-Scopes.
    print(f"  starts with 'github_pat_': {pat.startswith('github_pat_')}")
    print("  (a fine-grained PAT has no expiry visible over the API;")
    print("   check it in GitHub -> Settings -> Developer settings ->")
    print("   Personal access tokens -> Fine-grained tokens)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
