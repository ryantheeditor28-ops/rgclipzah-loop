"""Compare the two content sets on one YouTube channel: the /shorts tab and
the channel root tab (long-form uploads).

Usage:
    python scripts_agency/compare_tabs.py <channel-url>
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency.repost import _run_ytdlp  # noqa: E402


def listing(url: str, limit: int = 30) -> list[dict]:
    result = _run_ytdlp(
        ["--flat-playlist", "--dump-json", "--playlist-end", str(limit), url],
        timeout=240,
    )
    rows = []
    for line in (result.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            import json
            rows.append(json.loads(line))
        except Exception:  # noqa: BLE001
            pass
    return rows


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    base = sys.argv[1].strip().rstrip("/")
    if base.endswith("/shorts"):
        base = base[: -len("/shorts")]

    for label, url in (("SHORTS TAB", f"{base}/shorts"), ("ROOT TAB", base)):
        rows = listing(url)
        print(f"\n=== {label}  {url}  ({len(rows)} items) ===")
        for row in rows[:12]:
            dur = row.get("duration")
            print(f"  {row.get('id')}  dur={dur!s:>6}  views={row.get('view_count')!s:>9}  "
                  f"{str(row.get('title'))[:58]!r}")

    # upload dates need a full record, so fetch a couple of ids directly
    print("\n=== upload dates (full metadata) ===")
    for url in (f"{base}/shorts", base):
        rows = listing(url, limit=3)
        for row in rows[:3]:
            result = _run_ytdlp(
                ["--dump-json", "--no-warnings", "--skip-download",
                 f"https://www.youtube.com/watch?v={row.get('id')}"],
                timeout=180,
            )
            try:
                import json
                full = json.loads(result.stdout.splitlines()[0])
            except Exception:  # noqa: BLE001
                continue
            print(f"  {full.get('id')}  uploaded={full.get('upload_date')}  "
                  f"dur={full.get('duration')}  {str(full.get('title'))[:50]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
