"""Segment-length distribution for a long video, with several scene
thresholds so transition artefacts can be filtered out.

Usage:
    python scripts_agency/segments.py <video-file>
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def cuts(src: Path, threshold: float) -> list[float]:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(src),
         "-vf", f"select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    times = []
    for line in (result.stderr or "").splitlines():
        if "showinfo" not in line or "pts_time" not in line:
            continue
        try:
            times.append(float(line.split("pts_time:")[1].split()[0]))
        except (IndexError, ValueError):
            pass
    return times


def dedupe(times: list[float], window: float = 1.0) -> list[float]:
    out: list[float] = []
    for t in times:
        if not out or t - out[-1] > window:
            out.append(t)
    return out


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    src = Path(sys.argv[1])
    total = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(src)],
        capture_output=True, text=True).stdout.strip() or 0)
    print(f"{src.name}  duration {total:.0f}s\n")

    for threshold in (0.3, 0.45, 0.6):
        times = dedupe(cuts(src, threshold), window=1.0)
        print(f"threshold {threshold}: {len(times)} cuts")
        if not times:
            continue
        bounds = [0.0] + times + [total]
        lengths = [bounds[i + 1] - bounds[i] for i in range(len(bounds) - 1)]
        lengths = [x for x in lengths if x > 0.5]
        lengths.sort()
        mid = lengths[len(lengths) // 2]
        long_enough = [x for x in lengths if x >= 8]
        print(f"  segment lengths: min {lengths[0]:.1f}s  median {mid:.1f}s  "
              f"max {lengths[-1]:.1f}s")
        print(f"  segments >= 8s: {len(long_enough)} / {len(lengths)}   "
              f"(>=15s: {sum(1 for x in lengths if x >= 15)})")
        print(f"  first 12 boundaries: {[round(b,1) for b in bounds[:13]]}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
