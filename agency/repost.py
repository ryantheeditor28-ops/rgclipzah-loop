"""Repost engine: watch other people's posts (Reddit, TikTok, X) and repost them.

Operator spec:
    image posts -> instagram + facebook
    video posts -> instagram + facebook + youtube + x + tiktok (configured set)

Sources are profiles/subreddits pasted into the Automation tab. Each cycle the
engine lists a source's recent posts, skips everything already seen, downloads
the new media (yt-dlp with the operator's browser session; direct GET for
images) and packages it through the normal outbox queue:

    mode "gate"  package waits at the Approval Gate (default - nothing posts
                 without the operator)
    mode "auto"  package is approved and posted to its platforms right away

State lives in repost_state.json next to config.json: seen item keys (dedupe),
the last runs and per-item platform results for the UI.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import subprocess
import threading
import time
from pathlib import Path

from . import queue, reddit_ingest, seo
from .config import ROOT, load_config
from .portable import ytdlp_cmd, ytdlp_cookie_args, ytdlp_pot_args
from .logutil import log

STATE_PATH = ROOT / "repost_state.json"
WORK = ROOT / "media" / "repost"
UA = reddit_ingest.UA

PLATFORMS = ("youtube", "tiktok", "instagram", "facebook", "x")

# Title used for clips cut out of a compilation video. The real video titles
# in those uploads are just episode numbers ("45", "44"), which would end up
# in the caption. The owner wants no song name, no credit and no source
# name in the post - so the scene gets a neutral title of its own.
SPLIT_TITLE = "Movie Scene"

_DEFAULTS = {
    "sources": [],
    "mode": "gate",
    "video_platforms": ["instagram", "facebook", "youtube", "x", "tiktok"],
    "image_platforms": ["instagram", "facebook"],
    "interval_minutes": 2880,   # 48 hours - one post every two days
    "enabled": False,
    "daily_cap": 12,
    "daily_image_cap": 8,
    "daily_video_cap": 8,
    "max_age_h": 48,
    "min_post_gap_h": 48,
    "post_gap_slack_min": 15,
}

_lock = threading.Lock()          # one download/post cycle at a time
_running = False                  # mirrored into state for the UI


# ----------------------------------------------------------------- pending
# A "pending post" is a video the operator picked by URL and wants published
# on the next slot, ahead of anything the grab list finds. It lives in
# repost_state.json (the worker commits that file after every run), so the
# entry survives on the runner and is picked up by the next cycle:
#
#   "pending_posts": [
#     {"url": "https://www.youtube.com/shorts/xxxx",
#      "platforms": ["youtube", "instagram", "facebook"],
#      "hook": "optional caption hook"}
#   ]
#
# The first entry is consumed by the next cycle; it is removed from the list
# once it has been published (or dropped after repeated failures).

def _normalize_pending(raw) -> list[dict]:
    """Clean the pending_posts list: one dict per URL, known platforms only."""
    out: list[dict] = []
    if not isinstance(raw, list):
        return out
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url:
            continue
        plats = [p for p in dict.fromkeys(entry.get("platforms") or []) if p in PLATFORMS]
        item = {"url": url, "platforms": plats,
                "hook": str(entry.get("hook") or "").strip()[:120]}
        if entry.get("title"):
            item["title"] = str(entry["title"]).strip()[:120]
        try:
            item["attempts"] = max(0, int(entry.get("attempts", 0) or 0))
        except (TypeError, ValueError):
            item["attempts"] = 0
        out.append(item)
    return out


def _pending_entry(state: dict) -> dict | None:
    """The pending post the next cycle should publish, if any."""
    pending = state.get("config", {}).get("pending_posts") or []
    return pending[0] if pending else None


def _video_id(url: str) -> str:
    """The YouTube id inside a watch/shorts URL (falls back to a hash)."""
    m = re.search(r"(?:shorts/|watch\?v=|/v/)([A-Za-z0-9_-]{6,})", url or "")
    if m:
        return m.group(1)
    return hashlib.sha1((url or "").encode()).hexdigest()[:12]


def _run_pending_post(state: dict, rcfg: dict, agency: dict, pending: dict) -> tuple[dict | None, str]:
    """Publish one queued URL: download -> branded edit -> package -> post.

    Returns (state entry, error). The entry is None when the clip could not
    be produced; the pending slot stays queued (with an attempt counter) so
    the next cycle tries again.
    """
    url = str(pending.get("url") or "").strip()
    key = f"youtube:{_video_id(url)}"
    item = {"key": key, "title": pending.get("title") or url, "url": url,
            "permalink": url, "author": "", "kind": "video", "views": 0, "when": 0.0,
            "description": "", "forced_hook": str(pending.get("hook") or "")}
    entry = {"key": key, "source": "queued link", "title": item["title"],
             "kind": "video", "url": url, "at": _now_iso(), "status": "failed",
             "package": "", "results": [], "detail": ""}
    try:
        file, why = _download(item)
        if not file:
            return None, why or "download failed"
        # the source description is dropped by default - a queued clip gets a
        # clean house-style caption (hook + CTA + bio + hashtags), never the
        # original poster's text
        if not pending.get("keep_description"):
            item["description"] = ""
        clip = _edit_video(file, item, job_key=key)
        if not clip:
            return None, "Grand6 edit failed - see agency logs"
        platforms = list(pending.get("platforms") or rcfg["video_platforms"])
        meta = _package(item, clip, rcfg, agency, edited=True, platforms=platforms)
        entry["package"] = meta["id"]
        entry["title"] = item["title"]
        if rcfg["mode"] == "auto":
            results = _post_now(meta, agency)
            entry["results"] = [{"platform": r.get("platform", ""), "ok": bool(r.get("ok")),
                                 "url": r.get("url", ""), "error": str(r.get("error", ""))[:160],
                                 "quota": bool(r.get("quota"))} for r in results]
            entry["status"] = "posted" if any(r["ok"] for r in entry["results"]) else "failed"
            entry["detail"] = "; ".join(f"{r['platform']}: {r['error'] or 'posted'}"
                                        for r in entry["results"])
        else:
            entry["status"] = "packaged"
            entry["detail"] = "edited with Grand6, waiting at the Approval Gate"
        return entry, ""
    except Exception as exc:  # noqa: BLE001
        log(f"repost: queued link failed: {exc!r}", level="error")
        return None, repr(exc)[:300]


# ----------------------------------------------------------------- state

def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_state() -> dict:
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - missing/corrupt state starts fresh
        state = {}
    state.setdefault("config", dict(_DEFAULTS))
    state["config"] = normalize_config(state["config"])
    state.setdefault("seen", {})
    state.setdefault("runs", [])
    state.setdefault("items", [])
    state.setdefault("last_run", "")
    return state


def _save_state(state: dict) -> None:
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE_PATH)


def normalize_config(raw: dict) -> dict:
    cfg = {**_DEFAULTS, **(raw or {})}
    cfg["mode"] = "auto" if cfg.get("mode") == "auto" else "gate"
    cfg["pending_posts"] = _normalize_pending(cfg.get("pending_posts"))
    for key in ("video_platforms", "image_platforms"):
        want = cfg.get(key) or _DEFAULTS[key]
        cfg[key] = [p for p in dict.fromkeys(want) if p in PLATFORMS]
    if not cfg["video_platforms"]:
        cfg["video_platforms"] = list(_DEFAULTS["video_platforms"])
    if not cfg["image_platforms"]:
        cfg["image_platforms"] = list(_DEFAULTS["image_platforms"])
    for key, lo, hi in (("interval_minutes", 15, 10080), ("daily_cap", 1, 999),
                        ("daily_image_cap", 1, 999), ("daily_video_cap", 1, 999), ("max_age_h", 1, 720),
                        ("min_post_gap_h", 0, 168),
                        ("post_gap_slack_min", 0, 120)):
        try:
            cfg[key] = int(cfg.get(key, _DEFAULTS[key]))
        except (TypeError, ValueError):
            cfg[key] = _DEFAULTS[key]
        cfg[key] = max(lo, min(hi, cfg[key]))
    cfg["enabled"] = bool(cfg.get("enabled"))
    sources = []
    for s in cfg.get("sources") or []:
        if not isinstance(s, dict) or not s.get("url"):
            continue
        kind, ident = parse_source(str(s["url"]))
        if not kind:
            continue
        try:
            per_run = max(1, min(10, int(s.get("max_per_run", 3))))
        except (TypeError, ValueError):
            per_run = 3
        try:
            min_score = max(0, int(s.get("min_score", 100)))
        except (TypeError, ValueError):
            min_score = 100
        entry = {
            "id": s.get("id") or hashlib.sha1(f"{kind}:{ident}".encode()).hexdigest()[:8],
            "kind": kind, "url": s["url"], "ident": ident,
            "enabled": s.get("enabled", True), "max_per_run": per_run, "min_score": min_score,
            "edit": bool(s.get("edit", True)),
        }
        # a compilation source posts one scene per cycle instead of whole videos
        if s.get("split"):
            entry["split"] = True
            try:
                entry["split_max"] = max(1, min(50, int(s.get("split_max", 12))))
            except (TypeError, ValueError):
                entry["split_max"] = 12
        sources.append(entry)
    cfg["sources"] = sources
    return cfg


_DIM_FAIL = re.compile(r"not 9:16|aspect ratio is not supported|no video stream", re.I)


def _safe_name(key: str) -> str:
    return re.sub(r"[^\w-]", "", key)[:60] or hashlib.sha1(key.encode()).hexdigest()[:12]


def _raw_media_path(key: str) -> Path | None:
    """The downloaded media for a grab, if it is still on disk (raw, cached or edit-source)."""
    safe = _safe_name(key)
    for candidate in (WORK / f"{safe}.mp4", WORK / f"{safe}.jpg", WORK / f"{safe}.png",
                      ROOT / "jobs" / f"repost-{safe}" / "source.mp4"):
        if candidate.exists() and candidate.stat().st_size > 5_000:
            return candidate
    return None


def public_state() -> dict:
    """Everything the Automation tab needs, logs trimmed."""
    state = load_state()
    items = state["items"][-40:]
    for it in items:
        blob = it.get("detail", "") + " " + " ".join(str(r.get("error", "")) for r in it.get("results", []))
        it["reeditable"] = (it.get("status") == "failed" and bool(_DIM_FAIL.search(blob))
                            and _raw_media_path(it.get("key", "")) is not None)
    state["items"] = items
    state["runs"] = state["runs"][-15:]
    state["running"] = _running
    state["next_due"] = _next_due(state)
    return state


def _next_due(state: dict) -> str:
    if not state["config"].get("enabled") or not state.get("last_run"):
        return ""
    try:
        base = datetime.datetime.fromisoformat(state["last_run"])
    except ValueError:
        return ""
    return (base + datetime.timedelta(minutes=state["config"]["interval_minutes"])).isoformat(timespec="seconds")


def save_config(raw: dict) -> dict:
    with _lock:
        state = load_state()
        # a queued one-off must survive a config edit from the dashboard
        if "pending_posts" not in (raw or {}):
            raw = {**(raw or {}),
                   "pending_posts": state["config"].get("pending_posts") or []}
        state["config"] = normalize_config(raw)
        _save_state(state)
    log(f"repost: config saved ({len(state['config']['sources'])} source(s), mode={state['config']['mode']})")
    return public_state()


def set_watcher(enabled: bool) -> dict:
    with _lock:
        state = load_state()
        state["config"]["enabled"] = bool(enabled)
        _save_state(state)
    log(f"repost: watcher {'enabled' if enabled else 'paused'}")
    return public_state()


def watcher_due() -> bool:
    """True when the background watcher in the web app should fire a cycle."""
    if _running:
        return False
    state = load_state()
    if not state["config"].get("enabled"):
        return False
    due = _next_due(state)
    return bool(due) and datetime.datetime.now().astimezone() >= datetime.datetime.fromisoformat(due)


# ----------------------------------------------------------------- sources

def parse_source(url: str) -> tuple[str, str] | tuple[None, None]:
    """('reddit'|'tiktok'|'x'|'youtube'|'facebook', identifier) from a profile/subreddit URL."""
    u = url.strip()
    m = re.search(r"reddit\.com/(?:r/)?([A-Za-z0-9_]{2,21})", u)
    if m and "/comments/" not in u and "/media" not in u:
        return "reddit", m.group(1)
    m = re.search(r"tiktok\.com/@([A-Za-z0-9_.]{1,30})", u)
    if m:
        return "tiktok", m.group(1)
    m = re.search(r"(?:x|twitter)\.com/@?([A-Za-z0-9_]{1,15})(?:[/?#]|$)", u)
    if m:
        return "x", m.group(1)
    # youtube channel: /@handle, /channel/UC..., /c/name, /user/name
    m = re.search(r"youtube\.com/(?:@([A-Za-z0-9_.-]{3,40})|channel/([A-Za-z0-9_-]{10,})"
                  r"|(?:c|user)/([A-Za-z0-9_.-]{2,40}))", u)
    if m and ("watch?v=" not in u and not re.search(r"/shorts/[A-Za-z0-9_-]{6,}", u)):
        return "youtube", next(g for g in m.groups() if g)
    # facebook page (profile or videos/reels tab)
    m = re.search(r"facebook\.com/(?:profile\.php\?id=([0-9]{5,})|([A-Za-z0-9.\-]{3,60}?))(?:/videos|/reels)?(?:[/?#]|$)", u)
    if m and "watch" not in u and "/share/" not in u and "/reel/" not in u:
        return "facebook", m.group(1) or m.group(2)
    return None, None


def _run_ytdlp(args: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(
        [*ytdlp_cmd(), *ytdlp_cookie_args(), *ytdlp_pot_args(), "--no-warnings", *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )


_SEP = " §§ "  # titles can contain pipes; this separator survives them


def _listing_url(kind: str, url: str, ident: str) -> str:
    """The URL yt-dlp should flat-list for a source profile."""
    if kind == "youtube":
        tab = "shorts" if url.rstrip("/").endswith("/shorts") else "videos"
        if ident.startswith("UC"):
            return f"https://www.youtube.com/channel/{ident}/{tab}"
        if "/@" in url or f"/@{ident}" in url:
            return f"https://www.youtube.com/@{ident}/{tab}"
        return url  # /c/ and /user/ pages list fine as given
    if kind == "facebook" and not re.search(r"/(videos|reels)(?:[/?#]|$)", url):
        return f"https://www.facebook.com/{ident}/videos"
    return url


def _discover_profile(kind: str, url: str, max_age_h: int) -> list[dict]:
    """Recent posts of a TikTok / X / YouTube / Facebook profile via yt-dlp.

    --dump-single-json (not --print templates): yt-dlp pipes template output in
    the ANSI codepage on Windows (a § arrives as byte 0xA7, which UTF-8 decoding
    turns into U+FFFD and silently breaks line parsing), while JSON is
    ASCII-escaped and survives every codepage.
    """
    ident0 = (parse_source(url) or (None, None))[1] or ""
    res = _run_ytdlp([
        "--flat-playlist", "--playlist-end", "30", "--no-playlist-reverse", "--dump-single-json",
        _listing_url(kind, url, ident0),
    ], timeout=300)
    entries: list[dict] = []
    if (res.stdout or "").strip():
        try:
            entries = (json.loads(res.stdout).get("entries") or []) if res.stdout.lstrip().startswith("{") \
                else json.loads(res.stdout)
        except ValueError:
            entries = []
    if not entries and res.returncode != 0:
        why = (res.stderr or "").strip().splitlines()[-1][:180] if (res.stderr or "").strip() else "no output"
        hint = " — paste one of their post links into 'Grab & repost' instead" \
            if "Unsupported URL" in why or "blocked" in why.lower() else ""
        raise RuntimeError(f"could not list {url}: {why}{hint}")
    cutoff = time.time() - max_age_h * 3600
    ident = (parse_source(url) or (None, None))[1] or ""
    items, seen_ids = [], set()
    for e in entries:
        if not isinstance(e, dict):
            continue
        item_id = str(e.get("id") or "").strip()
        if not item_id or item_id in ("NA", "None"):
            continue
        try:
            stamp = float(e.get("timestamp") or 0.0)
        except (TypeError, ValueError):
            stamp = 0.0
        if stamp and stamp < cutoff:
            continue  # older than the freshness window
        page = str(e.get("webpage_url") or "")
        if not page.startswith("http"):
            # flat listings sometimes carry a bare id - rebuild the post URL
            page = (f"https://www.tiktok.com/@{ident}/video/{item_id}" if kind == "tiktok"
                    else f"https://www.youtube.com/watch?v={item_id}" if kind == "youtube"
                    else f"https://www.facebook.com/{ident}/videos/{item_id}" if kind == "facebook"
                    else f"https://x.com/{ident}/status/{item_id}")
        if item_id in seen_ids:
            continue
        seen_ids.add(item_id)
        try:
            views_n = int(float(e.get("view_count") or 0))
        except (TypeError, ValueError):
            views_n = 0
        items.append({
            "key": f"{kind}:{item_id}",
            "title": (str(e.get("title") or "") or f"{kind} post {item_id}")[:120],
            "url": page, "author": f"@{ident}",
            "kind": "video", "views": views_n, "when": stamp,
        })
    items.sort(key=lambda x: (x["views"], x["when"]), reverse=True)
    return items


def discover(source: dict, cfg: dict) -> list[dict]:
    """Fresh, unseen candidates for one source, best first."""
    if source["kind"] == "reddit":
        posts = reddit_ingest.fetch_posts(sub=source["ident"], limit=100)
        rc = dict(reddit_ingest.DEFAULTS)
        rc.update(min_score=source.get("min_score", 100), max_age_h=cfg["max_age_h"])
        ranked = reddit_ingest.judge(posts, {"reddit": rc})
        return [{
            "key": f"reddit:{r['id']}", "title": r["title"], "url": r["url"],
            "permalink": r["permalink"], "author": r["author"], "kind": r["kind"],
            "gallery": r["gallery"], "views": r["score"], "when": 0.0,
        } for r in ranked]
    return _discover_profile(source["kind"], source["url"], cfg["max_age_h"])


# ----------------------------------------------------------------- download

def _download_video(page_url: str, out: Path, max_height: int = 1080) -> tuple[Path | None, str]:
    """Fetch one post's video (+ its metadata json for the caption engine).
    Returns (file, failure reason)."""
    if out.exists() and out.stat().st_size > 50_000:
        return out, ""  # already on disk from an earlier attempt
    res = _run_ytdlp(["-f", f"bv*[height<={max_height}]+ba/b", "--merge-output-format", "mp4",
                      "--write-info-json", "--no-write-playlist-metafiles",
                      "-o", str(out), page_url],
                     timeout=1800)
    f = out if out.exists() else out.with_suffix(".mp4")
    if res.returncode == 0 and f.exists() and f.stat().st_size > 50_000:
        return f, ""
    why = (res.stderr or "").strip().splitlines()[-1][:200] if (res.stderr or "").strip() else "yt-dlp returned nothing"
    log(f"repost: yt-dlp download failed: {why}", level="error")
    return None, why


def _enrich_from_info(item: dict, out: Path) -> None:
    """Fold the real title/uploader/description from yt-dlp's info.json into the
    item — flat playlist listings often carry hashtag-only titles ('#movie')."""
    try:
        info_p = out.with_suffix(".info.json")
        if not info_p.exists():
            return
        info = json.loads(info_p.read_text(encoding="utf-8", errors="replace"))
        if str(info.get("title") or "").strip():
            item["title"] = str(info["title"])[:120]
        if str(info.get("description") or "").strip():
            item["description"] = str(info["description"])[:2000]
        up = str(info.get("uploader") or info.get("channel") or "").strip()
        if up:
            item["author"] = up if up.startswith("@") else f"@{up}"
    except Exception as exc:  # noqa: BLE001 - metadata is a bonus, never fatal
        log(f"repost: info.json parse failed for {item.get('key')}: {exc!r}")


def _download(item: dict, max_height: int = 1080) -> tuple[Path | None, str]:
    """Download the item's media. Returns (file, failure reason)."""
    WORK.mkdir(parents=True, exist_ok=True)
    safe = _safe_name(item["key"])
    if item["kind"] == "video":
        out = WORK / f"{safe}.mp4"
        f, why = _download_video(item.get("permalink") or item["url"] if item["key"].startswith("reddit:")
                                 else item["url"], out, max_height=max_height)
        if f:
            _enrich_from_info(item, out)
        return f, why
    url = (item.get("gallery") or [item["url"]])[0]
    ext = ".png" if ".png" in url.lower() else ".jpg"
    f = reddit_ingest._dl_image(url, WORK / f"{safe}{ext}")
    return (f, "" if f else "image host unreachable or post removed")


def _is_image(file: Path) -> bool:
    try:
        from .poster.base import probe_is_image

        return probe_is_image(file)
    except Exception:  # noqa: BLE001
        return False


# ----------------------------------------------------------------- packaging

def _hook(title: str) -> str:
    return reddit_ingest._hook_from_title(title)


def _edit_video(file: Path, item: dict, window: tuple[float, float] | None = None,
                job_key: str | None = None) -> Path | None:
    """Re-render a downloaded video with the bundled editclip transformer:
    branded 1080x1920 edit (punch-in or blur layout + hook + brand bug +
    loudnorm). Self-contained: runs on this PC and on Actions runners alike.
    Returns the edited clip, or None (reason in the logs).

    `window` restricts the render to one (start, length) slice of the source
    - used for compilation videos, where each post is a single scene cut out
    of a long upload.

    `job_key` names the working directory. Compilation videos need one
    directory per scene, otherwise the second scene would find the first
    one's source.mp4 already sitting there and reuse it."""
    from .config import ensure_dirs
    from . import editclip

    ensure_dirs()
    safe = _safe_name(job_key or item["key"])
    job = ROOT / "jobs" / f"repost-{safe}"
    (job / "edits").mkdir(parents=True, exist_ok=True)
    src = job / "source.mp4"
    if not src.exists():
        file.replace(src)
    try:
        dur = float(subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(src)], capture_output=True, text=True,
            timeout=60).stdout.strip() or 0)
    except ValueError:
        dur = 0.0
    start, end = (0.0, round(min(dur or 58.0, 58.0), 2))
    if window:
        start = float(window[0])
        end = round(start + float(window[1]), 2)
    (job / "candidates.json").write_text(json.dumps({
        "source": str(src),
        "info": {"webpage_url": item.get("permalink") or item["url"], "title": item["title"],
                 "channel": item.get("author", ""), "uploader": item.get("author", ""),
                 "description": item.get("description", "")},
        "candidates": [{"n": 1, "start": start, "end": end,
                        "score": int(item.get("views") or 0), "peak": None,
                        "why": [f"rgclipzah edit of {item['key'].split(':', 1)[0]}"]}],
    }, indent=1), encoding="utf-8")
    trim = (start, end - start) if window else None
    return editclip.render(src, job / "edits" / "clip_1.mp4", hook=_hook(item["title"]), trim=trim)


def _split_window(file: Path, item: dict, source: dict,
                  state: dict) -> tuple[tuple[float, float] | None, str]:
    """Pick the next scene window out of a long compilation video.

    Returns ((start, length), "") on success or (None, reason) when the
    video has no usable windows left.
    """
    from . import longclip

    used = _split_used(state, source["id"], item["key"])
    segments = longclip.detect_segments(file)
    if not segments:
        return None, "no usable scenes found in the compilation"
    if used >= len(segments):
        # every window has been posted - retire the video
        _mark_seen(state, source["id"], item["key"] + "#!")
        return None, f"all {len(segments)} scenes of this compilation have been posted"
    start, length = segments[used]
    log(f"repost: compilation {item['key']} -> scene {used + 1}/{len(segments)} "
        f"({start:.0f}s + {length:.0f}s)")
    return (start, length), ""


def _ts(seconds: float) -> str:
    """Seconds -> HH:MM:SS.mmm, the format yt-dlp wants for a section."""
    total = max(0.0, float(seconds))
    h = int(total // 3600)
    m = int((total % 3600) // 60)
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def _download_section(page_url: str, out: Path, start: float,
                      length: float) -> tuple[Path | None, str]:
    """Fetch just one scene out of a long video.

    yt-dlp's --download-sections asks ffmpeg for the byte range it needs,
    so a 25-second scene out of an 8-minute upload costs about 3 MB
    instead of the full 50 MB.
    """
    if out.exists() and out.stat().st_size > 50_000:
        return out, ""
    section = f"*{_ts(start)}-{_ts(start + length)}"
    res = _run_ytdlp(["-f", "bv*[height<=720]+ba/b", "--merge-output-format", "mp4",
                      "--write-info-json", "--no-write-playlist-metafiles",
                      "--download-sections", section,
                      "-o", str(out), page_url],
                     timeout=900)
    f = out if out.exists() else out.with_suffix(".mp4")
    if res.returncode == 0 and f.exists() and f.stat().st_size > 50_000:
        return f, ""
    why = ((res.stderr or "").strip().splitlines() or ["yt-dlp returned nothing"])[-1][:200]
    log(f"repost: section download failed: {why}", level="error")
    return None, why


def _download_split(item: dict, source: dict, state: dict) -> dict:
    """Fetch a compilation video, or just the one scene we need from it.

    The scene list is worked out once and cached in the state file, because
    scene detection needs the whole file while every post needs only a
    single scene. After the first post the download is a ~3 MB section
    instead of the full 50 MB upload.

    Returns a dict with:
      file   - the downloaded media, or None on failure
      trim   - the (start, length) window to render, or None when the
               downloaded file already IS that window
      index  - which scene of the compilation this is
      bounds - (start, length) of the scene, for the log line
      why    - failure reason
    """
    from . import longclip

    WORK.mkdir(parents=True, exist_ok=True)
    key = item["key"]
    page = item.get("permalink") or item["url"]
    used = _split_used(state, source["id"], key)
    cache = state.setdefault("split_segments", {})
    segments = cache.get(key)

    if segments:
        if used >= len(segments):
            _mark_seen(state, source["id"], key + "#!")
            return {"file": None, "trim": None, "index": used, "bounds": None,
                    "why": f"all {len(segments)} scenes of this compilation have been posted"}
        start, length = segments[used]
        safe = _safe_name(f"{key}#{used}")
        file, why = _download_section(page, WORK / f"{safe}.mp4", start, length)
        if not file:
            return {"file": None, "trim": None, "index": used, "bounds": (start, length),
                    "why": why}
        _enrich_from_info(item, WORK / f"{safe}.mp4")
        log(f"repost: compilation {key} -> scene {used + 1}/{len(segments)} "
            f"({start:.0f}s + {length:.0f}s)")
        return {"file": file, "trim": None, "index": used, "bounds": (start, length), "why": ""}

    # first time through: fetch the whole thing, find the scenes, cache them
    full, why = _download(item, max_height=720)
    if not full:
        return {"file": None, "trim": None, "index": used, "bounds": None, "why": why}
    segments = longclip.detect_segments(full)
    if not segments:
        # scene detection found nothing usable - fall back to the head of
        # the video so the post still goes out
        log(f"repost: no scenes found in {key}, using the first 58s instead")
        segments = [(0.0, 58.0)]
    cache[key] = [list(s) for s in segments]
    if used >= len(segments):
        _mark_seen(state, source["id"], key + "#!")
        return {"file": None, "trim": None, "index": used, "bounds": None,
                "why": f"all {len(segments)} scenes of this compilation have been posted"}
    start, length = segments[used]
    log(f"repost: compilation {key} -> scene {used + 1}/{len(segments)} "
        f"({start:.0f}s + {length:.0f}s)")
    return {"file": full, "trim": (start, length), "index": used,
            "bounds": (start, length), "why": ""}


def _ig_accepts(file: Path) -> bool:
    """Instagram image containers take ~4:5 through 1.91:1; ultra-wide shots fail."""
    try:
        from .media_probe import probe_streams

        v = [s for s in probe_streams(str(file)).get("streams", []) if s.get("codec_type") == "video"]
        if not v or not v[0].get("width") or not v[0].get("height"):
            return True  # cannot tell - let the API decide
        ratio = v[0]["width"] / v[0]["height"]
        return 0.5 <= ratio <= 1.91
    except Exception:  # noqa: BLE001
        return True


def _package(item: dict, file: Path, rcfg: dict, agency: dict, *, edited: bool = False,
             platforms: list[str] | None = None) -> dict:
    image = _is_image(file)
    platforms = list(platforms) if platforms else (rcfg["image_platforms"] if image
                                                  else rcfg["video_platforms"])
    platforms = [p for p in dict.fromkeys(platforms) if p in PLATFORMS]
    wide = image and not _ig_accepts(file)
    if wide:
        platforms = [p for p in platforms if p != "instagram"]
    meta = queue.new_package(
        file, hook=_hook(item["title"]), source_url=item.get("permalink") or item["url"],
        source_channel=item.get("author", ""), source_title=item["title"],
        source_description=item.get("description", ""),
        credit=item.get("author", ""), pillar="clip",
        layout="fill" if image else "blur", rule_check="PASS", platforms=platforms,
        notes=(f"repost {item['kind']} via {item['key'].split(':', 1)[0]} "
               f"({'grand6 edit' if edited else 'raw'})"
               + (", ultra-wide image so facebook only" if wide else "")),
    )
    # a queued one-off may carry its own hook line
    forced = str(item.get("forced_hook") or "").strip()
    if forced:
        meta["forced_hook"] = forced
        queue.save_meta(meta)
    # every post gets the strategist captions (hook, original description,
    # credit, CTA, platform-tuned hashtags) - images and videos alike
    for p, cap in seo.fill_captions(meta, cfg=agency).items():
        if p in platforms:
            queue.set_caption(meta, p, cap)
    return meta


def _post_now(meta: dict, cfg: dict) -> list[dict]:
    from . import orchestrator

    queue.approve(meta["id"])
    return orchestrator.post_one(meta["id"], cfg)


# ----------------------------------------------------------------- cycles

def _qkind(kind: str) -> str:
    """Quota bucket: images and galleries share the image cap."""
    return "image" if kind in ("image", "gallery") else "video"


def _posted_today(state: dict, qkind: str | None = None) -> int:
    today = datetime.date.today().isoformat()
    return sum(1 for it in state["items"]
               if it.get("at", "").startswith(today) and it.get("status") in ("posted", "packaged")
               and (qkind is None or _qkind(it.get("kind", "")) == qkind))


def _last_post_at(state: dict) -> datetime.datetime | None:
    """When the engine last produced a post (auto sends or gate approvals).

    Items are stamped with the local offset of whatever machine posted them
    (the Actions runner writes UTC, this PC writes +08:00), so the newest post
    is the newest *instant* - not the biggest ISO string. Comparing strings
    used to mis-read a UTC post from the runner as older than a local one and
    let the throttle fire an hour early.
    """
    best: datetime.datetime | None = None
    for it in state["items"]:
        if it.get("status") != "posted":
            continue
        raw = it.get("at") or ""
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


def _effective_gap_h(cfg: dict) -> float:
    """The gap we actually enforce: nominal gap minus a tolerance band.

    The external trigger (cron-job.org) fires on a fixed grid - hourly.
    A post is not stamped at the instant the trigger fires: discovery,
    download, render and upload take a few minutes, so the recorded
    timestamp lands a minute or two AFTER the slot. Comparing that stamp
    against the next slot with a strict `>= gap` rejects the next slot and
    pushes the post to the one after it - double the intended gap.

    The tolerance band lets the engine post on the first grid slot after
    the gap instead of skipping it, while still refusing to post twice
    inside one slot. With the 48-hour cadence that means 47h45m is enough
    to publish, and the next post lands one slot later.
    """
    try:
        gap = float(cfg.get("min_post_gap_h", 48) or 0)
    except (TypeError, ValueError):
        gap = 48.0
    try:
        slack = float(cfg.get("post_gap_slack_min", 0) or 0) / 60.0
    except (TypeError, ValueError):
        slack = 0.0
    return max(0.0, gap - slack)


def _mark_seen(state: dict, source_id: str, key: str) -> None:
    seen = state["seen"].setdefault(source_id, [])
    if key not in seen:
        seen.append(key)
    state["seen"][source_id] = seen[-400:]


def _seen_anywhere(state: dict, key: str) -> bool:
    """Has this item key already been used by ANY source?

    `state["seen"]` is a dict of source_id -> list of keys, so the same video
    listed under two different source ids would look unseen to both of them
    and get reposted twice. The same creator can be reached by more than one
    URL - @handle and channel-id resolve to the same channel - so the dedupe
    has to be global on the item key, not per source.
    """
    for keys in state.get("seen", {}).values():
        if key in keys:
            return True
    return False


def _split_used(state: dict, source_id: str, base_key: str) -> int:
    """How many clips have already been cut out of this long video.

    Split sources store one key per clip, `youtube:<id>#<n>`, so the count of
    used windows survives the 100-entry window that `state["items"]` keeps.
    """
    prefix = base_key + "#"
    return sum(1 for key in state.get("seen", {}).get(source_id, [])
               if key.startswith(prefix) and key[len(prefix):].isdigit())


def _split_exhausted(state: dict, source_id: str, base_key: str) -> bool:
    """True when every usable window in this long video has been posted."""
    return (base_key + "#!") in state.get("seen", {}).get(source_id, [])


def _attempts(state: dict, key: str) -> int:
    """How many times this item already failed - retried items stop at 3."""
    return sum(1 for it in state["items"] if it.get("key") == key)


def _caption_key(hook: str) -> str:
    """Caption identity: lowercased, every non-word char stripped."""
    return re.sub(r"[^\w]+", "", hook.lower())


def _dup_caption(state: dict, item: dict) -> bool:
    """True when this video's caption would repeat a recently posted one.

    Source creators sometimes title every upload the same, so video-ID
    dedupe alone let one caption ship on post after post. Compare captions
    instead: a fresh video whose caption matches the recent history is
    skipped. (Compilation scenes are exempt - they get numbered captions.)"""
    if item.get("kind") != "video":
        return False
    key = _caption_key(_hook(item["title"]))
    return bool(key) and key in state.get("hook_history", [])


def _remember_caption(state: dict, item: dict) -> None:
    """Record a shipped caption so the same text does not repeat soon."""
    key = _caption_key(_hook(item["title"]))
    if not key:
        return
    hist = [k for k in state.get("hook_history", []) if k != key]
    hist.append(key)
    state["hook_history"] = hist[-40:]


def _attempts_split(state: dict, key: str) -> int:
    """Failed attempts on a compilation video, counting every scene of it.

    A scene's entry is keyed `youtube:<id>#<n>`, so a plain key match would
    miss the failures. Only failures count - the successful scenes of a
    compilation are meant to pile up, and counting them would cut the
    video off after three posts.
    """
    prefix = key + "#"
    return sum(1 for it in state["items"]
               if it.get("status") not in ("posted", "packaged")
               and (it.get("key") == key
                    or str(it.get("key", "")).startswith(prefix)))


def run_cycle(only_source: str | None = None, max_items: int | None = None) -> dict:
    """One harvest+repost pass over every enabled source. Thread-safe."""
    global _running
    with _lock:
        if _running:
            return {"ok": False, "error": "A repost run is already in progress"}
        _running = True
    try:
        return _run_cycle_inner(only_source, max_items)
    finally:
        _running = False


def _run_cycle_inner(only_source: str | None, max_items: int | None) -> dict:
    cfg = load_config()
    rcfg = normalize_config({**load_state()["config"]})
    state = load_state()
    ran_at = _now_iso()
    made, failures = [], []
    made_kinds = {"image": 0, "video": 0}
    skipped = {"image": 0, "video": 0}
    quota_skipped: list[str] = []
    cap_left = rcfg["daily_cap"] - _posted_today(state)
    img_left = rcfg["daily_image_cap"] - _posted_today(state, "image")
    vid_left = rcfg["daily_video_cap"] - _posted_today(state, "video")
    # cap for the WHOLE cycle (owner rule: one post per cycle). It applies to
    # every source AND within a source's item loop - a single source with
    # max_per_run > 1 used to post several videos in one cycle (double-post).
    cycle_limit = cap_left if max_items is None else min(cap_left, max_items)
    if cap_left <= 0 or (img_left <= 0 and vid_left <= 0):
        summary = (f"daily caps reached ({rcfg['daily_cap']}/day"
                   f", {rcfg['daily_image_cap']} image, {rcfg['daily_video_cap']} video) - nothing downloaded")
        state["runs"] = [*state["runs"][-29:], {"at": ran_at, "ok": True, "summary": summary}]
        state["last_run"] = ran_at
        _save_state(state)
        return {"ok": True, "summary": summary, "items": []}

    # anti-spam spacing: in auto mode, keep a minimum gap between consecutive
    # posts so platforms don't flag the account for burst-posting. Unseen items
    # stay fresh - the next cycle after the gap picks them up.
    gap_h = rcfg.get("min_post_gap_h", 0)
    eff_gap_h = _effective_gap_h(rcfg)
    if rcfg["mode"] == "auto" and gap_h > 0:
        last_post = _last_post_at(state)
        if last_post:
            waited = datetime.datetime.now().astimezone() - last_post
            if waited < datetime.timedelta(hours=eff_gap_h):
                summary = (f"post throttle: last post {int(waited.total_seconds() // 60)} min ago, "
                           f"min gap {gap_h}h - waiting before the next send (anti-spam spacing)")
                state["runs"] = [*state["runs"][-29:], {"at": ran_at, "ok": True, "summary": summary}]
                state["last_run"] = ran_at
                _save_state(state)
                return {"ok": True, "summary": summary, "items": []}

    # A queued one-off (the operator picked a clip by URL) is published
    # FIRST and takes the whole slot: it is the next upload, so the regular
    # grab list does not also post in the same cycle. It waits for the same
    # post gap as everything else - "queued for the next slot", not "now".
    pending = _pending_entry(state)
    if pending:
        entry, err = _run_pending_post(state, rcfg, cfg, pending)
        state["items"] = [*state["items"][-99:], entry] if entry else state["items"]
        if entry and entry["status"] in ("posted", "packaged"):
            _mark_seen(state, "pending", entry["key"])
            made.append(entry)
            made_kinds["video"] += 1
            state["config"]["pending_posts"] = [
                p for p in (state["config"].get("pending_posts") or [])[1:]]
            summary = (f"queued link published: {entry['title'][:60]} "
                       f"({entry['detail'][:120]})")
            state["runs"] = [*state["runs"][-29:], {"at": ran_at, "ok": True, "summary": summary}]
            state["last_run"] = ran_at
            _save_state(state)
            return {"ok": True, "summary": summary, "items": made, "failures": failures}
        # failed: keep it queued (so it stays the next upload) and count the
        # attempt; after 3 failures it is dropped so the feed can resume
        attempts = int(pending.get("attempts", 0) or 0) + 1
        plist = list(state["config"].get("pending_posts") or [])
        if attempts >= 3:
            plist = plist[1:]
            failures.append(f"queued link failed 3 times: {err[:80]}")
        else:
            plist[0] = {**plist[0], "attempts": attempts}
            failures.append(f"queued link failed (attempt {attempts}): {err[:80]}")
        state["config"]["pending_posts"] = plist
        state["runs"] = [*state["runs"][-29:], {"at": ran_at, "ok": False,
                                                "summary": f"queued link failed: {err[:120]}",
                                                "error": err[:300]}]
        state["last_run"] = ran_at
        _save_state(state)
        return {"ok": False, "summary": f"queued link failed: {err[:120]}",
                "items": [], "failures": failures}

    for source in rcfg["sources"]:
        if only_source and source["id"] != only_source:
            continue
        if not source.get("enabled", True):
            continue
        if len(made) >= cycle_limit:
            break
        try:
            found = discover(source, rcfg)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{source['kind']} {source['ident']}: {exc}")
            state["runs"] = [*state["runs"][-29:], {"at": _now_iso(), "ok": False,
                                                    "summary": f"could not list {source['kind']} {source['ident']}",
                                                    "error": str(exc)[:300]}]
            _save_state(state)
            continue
        fresh = []
        for cand in found:
            if source.get("split"):
                # a compilation video stays fresh until its windows run out
                if _split_exhausted(state, source["id"], cand["key"]):
                    continue
                if _split_used(state, source["id"], cand["key"]) >= int(source.get("split_max", 8)):
                    continue
                if _attempts_split(state, cand["key"]) < 3:
                    fresh.append(cand)
                continue
            if _seen_anywhere(state, cand["key"]):
                continue
            if _attempts(state, cand["key"]) < 3:
                fresh.append(cand)
        dupes = 0 if source.get("split") else sum(1 for i in fresh if _dup_caption(state, i))
        if dupes:
            fresh = [i for i in fresh if not _dup_caption(state, i)]
        log(f"repost: {source['kind']} {source['ident']}: {len(fresh)} new of {len(found)}"
            + (f", {dupes} skipped (caption repeats a recent post)" if dupes else ""))
        for item in fresh[:source["max_per_run"]]:
            if len(made) >= cycle_limit:
                break
            qk = _qkind(item["kind"])
            if (qk == "image" and made_kinds["image"] >= img_left) or (qk == "video" and made_kinds["video"] >= vid_left):
                skipped[qk] += 1  # this kind's daily quota is used up
                continue
            entry = {"key": item["key"], "source": f"{source['kind']} {source['ident']}",
                     "title": item["title"], "kind": item["kind"], "url": item.get("permalink") or item["url"],
                     "at": _now_iso(), "status": "failed", "package": "", "results": [], "detail": ""}
            try:
                window = None
                bounds = None
                clip_index = 0
                scene_note = ""
                if source.get("split"):
                    # a compilation video: post one scene out of it as its
                    # own short-form clip
                    split = _download_split(item, source, state)
                    file, why = split["file"], split["why"]
                    window, bounds, clip_index = split["trim"], split["bounds"], split["index"]
                    if file:
                        # a scene's identity is the video plus the scene
                        # number, so the next cycle picks the next scene
                        entry["key"] = f"{item['key']}#{clip_index}"
                        entry["title"] = item["title"]
                        # every scene ships with a unique neutral caption -
                        # a bare "Movie Scene" would repeat on every scene
                        scene_no = int(state.get("scene_no", 0) or 0) + 1
                        state["scene_no"] = scene_no
                        item["title"] = f"{SPLIT_TITLE} #{scene_no}"
                        scene_note = (f"scene {clip_index + 1} of a compilation "
                                      f"({bounds[0]:.0f}s+{bounds[1]:.0f}s)")
                        entry["detail"] = scene_note
                else:
                    file, why = _download(item)
                if not file:
                    entry["detail"] = why or "download failed"
                else:
                    edited = False
                    job_key = entry["key"]
                    if source.get("edit", True) and not _is_image(file):
                        clip = _edit_video(file, item, window=window, job_key=job_key)
                        if clip:
                            file, edited = clip, True
                        else:
                            entry["detail"] = "Grand6 edit failed - see agency logs"
                            file = None
                    if file:
                        meta = _package(item, file, rcfg, cfg, edited=edited)
                        entry["package"] = meta["id"]
                        if rcfg["mode"] == "auto":
                            results = _post_now(meta, cfg)
                            entry["results"] = [{"platform": r.get("platform", ""), "ok": bool(r.get("ok")),
                                                 "url": r.get("url", ""), "error": str(r.get("error", ""))[:160],
                                                 "quota": bool(r.get("quota"))}
                                                for r in results]
                            entry["status"] = "posted" if any(r["ok"] for r in entry["results"]) else "failed"
                            entry["detail"] = ((scene_note + "; ") if scene_note else "") + "; ".join(
                                f"{r['platform']}: {r['error'] or 'posted'}" for r in entry["results"])
                            for r in entry["results"]:
                                if r.get("quota"):
                                    quota_skipped.append(r["platform"])
                                    log(f"repost: {r['platform']} daily quota reached - "
                                        f"skipping {r['platform']} this cycle")
                        else:
                            entry["status"] = "packaged"
                            entry["detail"] = ((scene_note + "; ") if scene_note else "") + (
                                "edited with Grand6, " if edited else "") + "waiting at the Approval Gate"
            except Exception as exc:  # noqa: BLE001
                entry["detail"] = repr(exc)[:300]
                log(f"repost: item {item['key']} failed: {exc!r}", level="error")
            state["items"] = [*state["items"][-99:], entry]
            if entry["status"] in ("posted", "packaged"):
                # failures stay fresh and retry (max 3)
                _mark_seen(state, source["id"], entry["key"])
                if entry["key"] != item["key"]:
                    # the base video is consumed too, so it is not picked up
                    # again as a whole
                    _mark_seen(state, source["id"], item["key"])
                _remember_caption(state, item)
                made.append(entry)
                made_kinds[qk] += 1
            else:
                failures.append(f"{entry['title'][:50]}: {entry['detail'][:80]}")
            _save_state(state)
    skipped_note = ""
    if skipped["image"] or skipped["video"]:
        skipped_note = (f", {skipped['image'] + skipped['video']} skipped by caps "
                        f"({skipped['image']} image, {skipped['video']} video)")
    if quota_skipped:
        skipped_note += (", " + ", ".join(sorted(set(quota_skipped)))
                         + " skipped (daily quota reached)")
    state["runs"] = [*state["runs"][-29:], {"at": ran_at, "ok": not failures or bool(made),
                                            "summary": f"{len(made)} new post(s) processed "
                                                       f"({made_kinds['image']} image, {made_kinds['video']} video)"
                                                       + (f", {len(failures)} failed" if failures else "")
                                                       + skipped_note}]
    state["last_run"] = ran_at
    _save_state(state)
    return {"ok": True, "summary": f"{len(made)} processed, {len(failures)} failed",
            "items": made, "failures": failures}


def reedit(key: str) -> dict:
    """Give a failed grab another life: videos go through the Grand6 editor
    (9:16) and re-post; images re-package with the current platform routing."""
    global _running
    key = (key or "").strip()
    if not key:
        return {"ok": False, "error": "Missing grab key"}
    with _lock:
        if _running:
            return {"ok": False, "error": "A repost run is already in progress"}
        _running = True
    try:
        state = load_state()
        rcfg = normalize_config({**state["config"]})
        cfg = load_config()
        entry = next((it for it in reversed(state["items"]) if it.get("key") == key), None)
        if not entry:
            return {"ok": False, "error": "That grab is no longer in the list"}
        raw = _raw_media_path(key)
        if not raw:
            return {"ok": False, "error": "The downloaded file is gone — grab it again with 'Grab & repost'"}
        item = {"key": key, "title": entry.get("title", ""), "url": entry.get("url", ""),
                "author": "", "kind": entry.get("kind", "video"), "views": 0, "when": 0.0}
        edited = False
        if not _is_image(raw):
            clip = _edit_video(raw, item)
            if not clip:
                return {"ok": False, "error": "Grand6 edit failed — see agency logs"}
            raw, edited = clip, True
        meta = _package(item, raw, rcfg, cfg, edited=edited)
        new_entry = {**entry, "at": _now_iso(), "status": "packaged", "package": meta["id"],
                     "results": [], "detail": ("re-edited with Grand6, " if edited else "re-packaged, ")
                                             + "waiting at the Approval Gate"}
        if rcfg["mode"] == "auto":
            results = _post_now(meta, cfg)
            new_entry["results"] = [{"platform": r.get("platform", ""), "ok": bool(r.get("ok")),
                                     "url": r.get("url", ""), "error": str(r.get("error", ""))[:160]}
                                    for r in results]
            new_entry["status"] = "posted" if any(r["ok"] for r in new_entry["results"]) else "failed"
            new_entry["detail"] = ("re-edited with Grand6 · " if edited else "") + "; ".join(
                f"{r['platform']}: {r['error'] or 'posted'}" for r in new_entry["results"])
        state["items"] = [*state["items"][-99:], new_entry]
        try:  # remember the source item so the watcher does not grab it again
            kind = key.split(":", 1)[0]
            ident = (entry.get("source", "").split(" ", 1) + [""])[1]
            source = next((s for s in rcfg["sources"] if s["kind"] == kind and s["ident"] == ident), None)
            if source:
                _mark_seen(state, source["id"], key)
        except Exception:  # noqa: BLE001
            pass
        _save_state(state)
        log(f"repost: re-edit {key} -> {new_entry['status']} ({meta['id']})")
        return {"ok": True, "status": new_entry["status"], "package": meta["id"]}
    except Exception as exc:  # noqa: BLE001
        log(f"repost: re-edit {key} failed: {exc!r}", level="error")
        return {"ok": False, "error": repr(exc)[:300]}
    finally:
        _running = False


def ingest_single(url: str, *, edit: bool | None = None, force_auto: bool = False) -> dict:
    """Grab ONE post link (reddit / tiktok / x / youtube ...) and package it now.

    edit=None (Automation card): reddit links take the proven reddit flow, everything
    else is packaged raw and only auto-posts when the repost mode says so.
    edit=True/False (Home toggle): the operator picked the pipeline - AI edit first or
    raw - and force_auto posts the result the moment it is ready.
    """
    global _running
    url = (url or "").strip()
    if not url:
        return {"ok": False, "error": "Paste a post link first"}
    with _lock:
        if _running:
            return {"ok": False, "error": "A repost run is already in progress"}
        _running = True
    try:
        cfg = load_config()
        rcfg = normalize_config({**load_state()["config"]})
        auto = force_auto or rcfg["mode"] == "auto"
        key = f"single:{hashlib.sha1(url.encode()).hexdigest()[:12]}"
        state = load_state()
        if edit is None and (parse_source(url)[0] == "reddit" or "reddit.com" in url):
            # the proven reddit path; hand it our platform routing for videos
            single_cfg = json.loads(json.dumps(cfg))
            single_cfg["platforms"] = list(dict.fromkeys(rcfg["video_platforms"]))
            pkg = reddit_ingest.ingest_url(url, cfg=single_cfg)
            if not pkg:
                return {"ok": False, "error": "Reddit ingest failed (see logs) - image posts route to IG + FB"}
            entry = {"key": key, "source": "operator link",
                     "title": pkg.get("hook", "reddit post"), "kind": "image" if probe_image(pkg) else "video",
                     "url": url, "at": _now_iso(), "status": "packaged", "package": pkg["id"],
                     "results": [], "detail": "waiting at the Approval Gate"}
            state["items"] = [*state["items"][-99:], entry]
            _save_state(state)
            return {"ok": True, "package": pkg["id"], "status": entry["status"]}
        # anything yt-dlp understands: download, optionally edit, classify, package, post
        item = {"key": key, "title": url.rsplit("/", 1)[-1] or url,
                "url": url, "author": "", "kind": "video", "views": 0, "when": 0.0}
        res = _run_ytdlp(["--skip-download", "--dump-single-json", url], timeout=300)
        meta_ok = False
        if res.returncode == 0 and res.stdout.strip():
            try:
                meta_j = json.loads(res.stdout)
                title, uploader = str(meta_j.get("title") or ""), str(meta_j.get("uploader") or "")
                meta_ok = True
            except ValueError:
                title, uploader = "", ""
        if meta_ok:
            if title:
                item["title"] = title[:120]
            if uploader:
                item["author"] = f"@{uploader}" if not str(uploader).startswith("@") else str(uploader)
            if str(meta_j.get("description") or "").strip():
                item["description"] = str(meta_j["description"])[:2000]
        file, why = _download(item)
        if not file:
            return {"ok": False, "error": f"Download failed - {why or 'yt-dlp could not fetch this post'}"}
        edited = False
        if edit and not _is_image(file):
            clip = _edit_video(file, item)
            if not clip:
                return {"ok": False, "error": "Grand6 edit failed - see agency logs"}
            file, edited = clip, True
        meta = _package(item, file, rcfg, cfg, edited=edited)
        entry = {"key": key, "source": "home ingest" if force_auto else "operator link",
                 "title": item["title"], "kind": "image" if probe_image(meta) else "video",
                 "url": url, "at": _now_iso(), "status": "packaged", "package": meta["id"],
                 "results": [],
                 "detail": (("edited with Grand6, " if edited else "") + "waiting at the Approval Gate")}
        if auto:
            results = _post_now(meta, cfg)
            entry["results"] = [{"platform": r.get("platform", ""), "ok": bool(r.get("ok")),
                                 "url": r.get("url", ""), "error": str(r.get("error", ""))[:160]} for r in results]
            entry["status"] = "posted" if any(r["ok"] for r in entry["results"]) else "failed"
            entry["detail"] = ("edited with Grand6 · " if edited else "") + "; ".join(
                f"{r['platform']}: {r['error'] or 'posted'}" for r in entry["results"])
        state["items"] = [*state["items"][-99:], entry]
        _save_state(state)
        log(f"repost: single ingest {url[:60]} -> {entry['status']} ({meta['id']})")
        return {"ok": True, "package": meta["id"], "status": entry["status"]}
    except Exception as exc:  # noqa: BLE001
        log(f"repost: single ingest failed: {exc!r}", level="error")
        return {"ok": False, "error": repr(exc)[:300]}
    finally:
        _running = False


def probe_image(meta_or_id: dict | str) -> bool:
    """True when the packaged media is a still image."""
    try:
        from .poster.base import probe_is_image

        meta = meta_or_id if isinstance(meta_or_id, dict) else queue.load_meta(meta_or_id)
        return probe_is_image(queue.pkg_dir(meta) / meta.get("video", "video.mp4"))
    except Exception:  # noqa: BLE001
        return False
