"""Structural checks on a compilation video, without looking at any frames.

Runs ffmpeg's freeze, black and silence detectors over the head of the file
to tell whether the opening is a static title card, a black screen or a
normal moving scene - those all change what should be posted first.

Usage:
    python scripts_agency/head_check.py <video-file> [seconds]
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def run(args: list[str]) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=900)
    return result.stderr or ""


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    src = Path(sys.argv[1])
    head = sys.argv[2] if len(sys.argv) > 2 else "45"

    common = ["ffmpeg", "-hide_banner", "-nostats", "-t", head, "-i", str(src)]

    frozen = run(common + ["-vf", "freezedetect=n=-60dB:d=1.5", "-an", "-f", "null", "-"])
    print("=== freeze (a static title card shows up here) ===")
    lines = [ln for ln in frozen.splitlines() if "freeze" in ln]
    for ln in lines[:20]:
        print("  " + ln.split("freezedetect")[-1].strip())
    if not lines:
        print("  no frozen frames - the picture keeps moving")

    black = run(common + ["-vf", "blackdetect=d=0.6:pix_th=0.10", "-an", "-f", "null", "-"])
    print("\n=== black ===")
    lines = [ln for ln in black.splitlines() if "black_start" in ln]
    for ln in lines[:20]:
        print("  " + ln.split("blackdetect")[-1].strip())
    if not lines:
        print("  no black screens")

    silence = run(common + ["-af", "silencedetect=n=-45dB:d=1.0", "-vn", "-f", "null", "-"])
    print("\n=== silence ===")
    lines = [ln for ln in silence.splitlines() if "silence_" in ln]
    for ln in lines[:20]:
        print("  " + ln.split("]")[-1].strip())
    if not lines:
        print("  no silence - audio runs the whole way")

    print("\n=== loudness per 5s window (a music-only intro reads differently) ===")
    loud = run(common + ["-af", "astats=metadata=1:reset=5,ametadata=print:key=lavfi.astats.Overall.RMS_level",
                          "-vn", "-f", "null", "-"])
    stamps = [ln for ln in loud.splitlines() if "pts_time" in ln and "RMS_level" in ln]
    for ln in stamps[:12]:
        print("  " + " ".join(ln.split()[-3:]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
