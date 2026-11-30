"""Work out what a long video actually contains.

Downloads a low-res copy and runs ffmpeg scene detection to count cuts, so
we can tell a compilation of many short clips from one long scene.

Usage:
    python scripts_agency/probe_long.py <youtube-url>
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agency.repost import _run_ytdlp  # noqa: E402

OUT = Path(r"C:\Users\ryang\AppData\Local\Temp\opencode\longprobe")
OUT.mkdir(parents=True, exist_ok=True)


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    url = sys.argv[1].strip()

    stem = OUT / "src"
    result = _run_ytdlp(
        ["-f", "bv*[height<=360]+ba/b", "--merge-output-format", "mp4",
         "-o", f"{stem}.%(ext)s", url],
        timeout=900,
    )
    if result.returncode != 0:
        print("download failed:", (result.stderr or "")[-600:])
        return 1

    files = sorted(OUT.glob("src.*"))
    if not files:
        print("no file produced")
        return 1
    src = files[0]
    size_mb = src.stat().st_size / 1e6
    print(f"downloaded {src.name}  {size_mb:.1f} MB")

    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=width,height,r_frame_rate", "-of", "json", str(src)],
        capture_output=True, text=True,
    )
    print("probe:", probe.stdout.strip()[:400])

    # scene detection
    scene = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(src),
         "-vf", "select='gt(scene,0.3)',showinfo", "-an", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    cuts = [ln for ln in (scene.stderr or "").splitlines() if "showinfo" in ln and "pts_time" in ln]
    times = []
    for line in cuts:
        try:
            t = line.split("pts_time:")[1].split()[0]
            times.append(float(t))
        except (IndexError, ValueError):
            pass
    print(f"\nscene cuts detected: {len(times)}")
    if times:
        print(f"  first 15 cut times: {[round(t, 1) for t in times[:15]]}")
        gaps = [round(times[i + 1] - times[i], 1) for i in range(len(times) - 1)]
        if gaps:
            avg = sum(gaps) / len(gaps)
            print(f"  avg gap between cuts: {avg:.1f}s   -> ~{len(times)} segments "
                  f"over {times[-1]:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
