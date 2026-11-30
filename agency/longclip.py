"""Split long videos into individual short clips.

Some source channels publish compilations - one 8-minute video containing
dozens of distinct scenes, uploaded in a numbered series (37, 38, 39 ...).
Posting those whole is not an option:

  * YouTube rejects anything over 3 minutes on a Shorts channel
  * an 8-minute reel is a completely different thing from the rest of the feed
  * nine videos would be exhausted in 18 hours at one post every 2 hours

So this module finds the scene boundaries inside a long video and hands back
one window at a time. The repost loop turns each window into its own
short-form post, and the used windows are tracked per video so the next
cycle picks up the next one.

Scene detection uses ffmpeg's `select='gt(scene,threshold)'`, which reports
a cut wherever the visual content changes sharply. The raw cut list is noisy
(fast transitions get detected twice), so cuts are de-duplicated and short
stretches are merged until every window is usable on its own.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

# scene-detection sensitivity. 0.3 finds every cut but doubles up on
# whip-pans and flash transitions; 0.45 gives the cleanest scene list.
DEFAULT_THRESHOLD = 0.45
# a window shorter than this is not worth posting on its own
MIN_SEGMENT_SEC = 12.0
# a window longer than this gets chopped so the post stays short-form
MAX_SEGMENT_SEC = 50.0
# cuts closer together than this are the same transition seen twice
CUT_MERGE_SEC = 1.0


def probe_duration(src: Path) -> float:
    """Length of a media file in seconds (0.0 when it cannot be read)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(src)],
            capture_output=True, text=True, timeout=60,
        )
        return float((out.stdout or "0").strip() or 0)
    except (ValueError, subprocess.SubprocessError):
        return 0.0


def _scene_cuts(src: Path, threshold: float = DEFAULT_THRESHOLD) -> list[float]:
    """Times (seconds) where the picture changes sharply."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(src),
             "-vf", f"select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=900,
        )
    except subprocess.SubprocessError:
        return []

    times: list[float] = []
    for line in (result.stderr or "").splitlines():
        if "showinfo" not in line or "pts_time" not in line:
            continue
        match = re.search(r"pts_time:([0-9.]+)", line)
        if match:
            times.append(float(match.group(1)))
    return times


def _merge_cuts(times: list[float], window: float = CUT_MERGE_SEC) -> list[float]:
    merged: list[float] = []
    for t in sorted(times):
        if not merged or t - merged[-1] > window:
            merged.append(t)
    return merged


def detect_segments(
    src: Path,
    threshold: float = DEFAULT_THRESHOLD,
    min_len: float = MIN_SEGMENT_SEC,
    max_len: float = MAX_SEGMENT_SEC,
) -> list[tuple[float, float]]:
    """Usable windows inside a long video, as (start_seconds, length_seconds).

    Short stretches are folded into the following scene rather than dropped,
    and overly long scenes are split into even pieces, so the returned list
    contains only windows that stand on their own.
    """
    duration = probe_duration(src)
    if duration <= 0:
        return []

    cuts = _merge_cuts(_scene_cuts(src, threshold))
    bounds = [0.0] + [c for c in cuts if 0.0 < c < duration] + [duration]

    raw = [(bounds[i], bounds[i + 1] - bounds[i]) for i in range(len(bounds) - 1)]
    raw = [(s, d) for s, d in raw if d > 0.4]

    segments: list[tuple[float, float]] = []
    carry_start: float | None = None
    carry_len = 0.0

    for start, length in raw:
        # a scene longer than the cap becomes several even windows
        if length > max_len:
            if carry_start is not None:
                if carry_len >= min_len:
                    segments.append((carry_start, carry_len))
                carry_start, carry_len = None, 0.0
            pieces = int(length // max_len)
            for i in range(pieces):
                segments.append((start + i * max_len, max_len))
            remainder = length - pieces * max_len
            if remainder >= min_len:
                segments.append((start + pieces * max_len, remainder))
            elif remainder > 0 and segments:
                s, d = segments[-1]
                segments[-1] = (s, d + remainder)
            continue

        if carry_start is None:
            carry_start, carry_len = start, length
        else:
            carry_len += length

        if carry_len >= min_len:
            segments.append((carry_start, carry_len))
            carry_start, carry_len = None, 0.0

    # trailing remainder: keep it if it is usable, otherwise fold it back
    if carry_start is not None:
        if carry_len >= min_len:
            segments.append((carry_start, carry_len))
        elif segments:
            s, d = segments[-1]
            segments[-1] = (s, d + carry_len)
        else:
            segments.append((carry_start, carry_len))

    return [(round(s, 2), round(d, 2)) for s, d in segments if d >= 3.0]
