"""YouTube video retrieval with yt-dlp (permitted videos only).

ClipPilot fetches a YouTube video only after the user confirms they own it,
have the creator's permission, or that it carries a reuse licence (YouTube's
"Creative Commons Attribution" option).  What this module deliberately does
NOT do:

  * no cookies, no sign-in, no account tokens: private, members-only and
    age-restricted videos (which need a login) are refused;
  * no DRM circumvention: formats YouTube marks as DRM-protected are refused;
  * no proxy/geo-bypass and no attempt to get around "confirm you're not a
    bot" checks or rate limits - they are reported to the user instead.

Storage: yt-dlp writes into a private folder under TEMP_DIR on D:; the merged
MP4 is then moved (same drive, no copy) into UPLOADS_DIR.  Video is capped at
YOUTUBE_MAX_HEIGHT (720p by default) so analysis/export stay light on 8 GB RAM.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Callable, Optional

from app.config import (
    DENO_EXE,
    FFMPEG_BIN_DIR,
    MAX_VIDEO_SIZE,
    TEMP_DIR,
    YOUTUBE_MAX_DURATION,
    YOUTUBE_MAX_HEIGHT,
    YTDLP_CACHE_DIR,
)

logger = logging.getLogger(__name__)

FREE_SPACE_MARGIN = 1024 ** 3          # keep at least 1 GB free on D:
TEMP_PREFIX = "ytdl_"                  # startup clean-up removes TEMP_DIR/ytdl_*
CC_BY = "creative commons"


class YouTubeRetrievalError(ValueError):
    """User-facing retrieval problem."""


class RetrievalCancelled(Exception):
    pass


# --------------------------------------------------------------------------- availability

def retrieval_status() -> dict:
    """Is the retrieval tool-chain installed?  Never raises."""
    try:
        import yt_dlp  # noqa: F401
        version = yt_dlp.version.__version__
    except Exception:
        return {"available": False, "reason": "yt-dlp is not installed in the backend environment."}
    try:
        import yt_dlp_ejs  # noqa: F401
    except Exception:
        return {"available": False, "version": version,
                "reason": "yt-dlp-ejs is missing (needed for YouTube). Run: pip install yt-dlp-ejs"}
    if not Path(DENO_EXE).is_file():
        return {"available": False, "version": version,
                "reason": f"The Deno JavaScript runtime YouTube needs was not found at {DENO_EXE}."}
    return {"available": True, "version": version, "reason": None}


def _base_options() -> dict:
    YTDLP_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "cachedir": str(YTDLP_CACHE_DIR),
        "js_runtimes": {"deno": {"path": str(DENO_EXE)}},
        "ffmpeg_location": str(FFMPEG_BIN_DIR),
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        # No cookies / credentials / geo-bypass: public access only
        "cookiefile": None,
        "geo_bypass": False,
        "logger": _QuietLogger(),
    }


class _QuietLogger:
    def debug(self, msg):  # yt-dlp is chatty; keep our log readable
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        logger.debug(f"yt-dlp: {msg}")

    def error(self, msg):
        logger.info(f"yt-dlp: {msg}")


# --------------------------------------------------------------------------- errors

def friendly_error(message: str) -> str:
    """Map yt-dlp/YouTube errors to clear, honest messages."""
    m = (message or "").lower()
    if "private video" in m:
        return "This video is private. ClipPilot only retrieves public or unlisted videos and doesn't sign in."
    if "members-only" in m or "join this channel" in m:
        return "This is a members-only video. ClipPilot doesn't sign in, so it can't retrieve it."
    if "confirm your age" in m or "age-restricted" in m or "inappropriate for some users" in m:
        return "This video is age-restricted and needs a signed-in account. ClipPilot doesn't sign in, so it can't retrieve it."
    if "not a bot" in m or "sign in to confirm" in m:
        return ("YouTube is asking for a sign-in to confirm this isn't automated traffic. "
                "ClipPilot doesn't bypass that check. Try again later.")
    if "drm" in m:
        return "This video is DRM-protected. ClipPilot doesn't circumvent DRM."
    if "not available in your country" in m or "geo" in m and "restrict" in m:
        return "YouTube says this video isn't available in your country. ClipPilot doesn't bypass region restrictions."
    if "video unavailable" in m or "has been removed" in m or "no longer available" in m or "does not exist" in m:
        return "YouTube says this video is unavailable (removed, blocked or never existed)."
    if "premieres in" in m or "live event will begin" in m or "is_upcoming" in m:
        return "This video hasn't premiered yet. Try again once it's published."
    if "http error 429" in m or "too many requests" in m:
        return "YouTube is rate-limiting requests from this connection. Wait a while and try again."
    if "http error 403" in m:
        return "YouTube refused the download (HTTP 403). It may be restricted; ClipPilot doesn't bypass restrictions."
    if any(k in m for k in ("timed out", "getaddrinfo", "connection", "network is unreachable", "urlopen error",
                            "remote end closed", "ssl")):
        return "Network problem while talking to YouTube. Check your internet connection and try again."
    if "requested format is not available" in m:
        return "YouTube didn't offer a downloadable video format for this link."
    if "ffmpeg" in m or "merging" in m or "postprocess" in m:
        return f"FFmpeg couldn't combine the downloaded video and audio: {message[:200]}"
    return f"YouTube retrieval failed: {message[:300]}"


# --------------------------------------------------------------------------- inspection

def inspect(url: str) -> dict:
    """Read the video's public details with yt-dlp (no media downloaded).

    Returns a summary including whether it can be retrieved and why not.
    Raises YouTubeRetrievalError with a user-facing message.
    """
    status = retrieval_status()
    if not status["available"]:
        raise YouTubeRetrievalError(f"YouTube retrieval isn't set up: {status['reason']}")
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL({**_base_options(), "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as e:
        raise YouTubeRetrievalError(friendly_error(str(e)))
    except Exception as e:
        raise YouTubeRetrievalError(friendly_error(str(e)))
    return summarise(info)


def summarise(info: dict) -> dict:
    """Turn a yt-dlp info dict into ClipPilot's summary + eligibility."""
    formats = info.get("formats") or []
    blockers = []
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        blockers.append("Live streams (and streams that just ended) can't be clipped. Try again once it's a normal video.")
    if formats and all(f.get("has_drm") for f in formats):
        blockers.append("This video is DRM-protected. ClipPilot doesn't circumvent DRM.")
    if info.get("availability") in ("private", "premium_only", "subscriber_only", "needs_auth"):
        blockers.append("This video needs a signed-in account. ClipPilot doesn't sign in.")
    duration = info.get("duration") or 0
    if duration and duration > YOUTUBE_MAX_DURATION:
        blockers.append(f"This video is longer than {YOUTUBE_MAX_DURATION // 3600} hours, which is too much for this computer.")

    usable = [f for f in formats if not f.get("has_drm")]
    est = estimate_size(usable, duration)
    if est and est > MAX_VIDEO_SIZE:
        blockers.append("The video would be larger than 2 GB at 720p, which is too much for this computer.")

    licence = info.get("license") or ""
    return {
        "video_id": info.get("id"),
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "channel_url": info.get("channel_url") or info.get("uploader_url"),
        "duration": duration,
        "thumbnail": info.get("thumbnail"),
        "licence": licence or "Standard YouTube License",
        "reuse_licence": CC_BY in licence.lower(),
        "availability": info.get("availability"),
        "estimated_bytes": est,
        "max_height": YOUTUBE_MAX_HEIGHT,
        "retrievable": not blockers,
        "blockers": blockers,
    }


def estimate_size(formats: list, duration: float) -> Optional[int]:
    """Rough size of the chosen 720p video + best audio, for the space check."""
    if not formats:
        return None

    def size(f):
        if f.get("filesize"):
            return f["filesize"]
        if f.get("filesize_approx"):
            return f["filesize_approx"]
        if f.get("tbr") and duration:
            return int(f["tbr"] * 1000 / 8 * duration)
        return 0

    videos = [f for f in formats if f.get("vcodec") not in (None, "none") and (f.get("height") or 0) <= YOUTUBE_MAX_HEIGHT]
    audios = [f for f in formats if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")]
    v = max((size(f) for f in videos), default=0)
    a = max((size(f) for f in audios), default=0)
    return (v + a) or None


# --------------------------------------------------------------------------- download

def audio_format_selector() -> str:
    # A modest-bitrate audio stream is plenty for Whisper (it resamples to
    # 16 kHz mono) and is ~0.4-0.6 MB per minute instead of ~5+ MB for video.
    return "ba[abr>=40][abr<=96]/ba[abr<=160]/ba/b[height<=360]"


def section_format_selector() -> str:
    """Separate video + audio over plain HTTPS so FFmpeg can seek with range
    requests and fetch only the needed bytes."""
    h = YOUTUBE_MAX_HEIGHT
    return (f"bv*[height<={h}][vcodec^=avc1][protocol=https]+ba[ext=m4a][protocol=https]/"
            f"bv*[height<={h}][protocol=https]+ba[protocol=https]/"
            f"b[height<={h}][protocol=https]")


def format_selector() -> str:
    h = YOUTUBE_MAX_HEIGHT
    # Prefer H.264 MP4 + AAC (fast to decode, no re-encode needed for merging),
    # then any codec up to the height cap, then a single combined file.
    return (f"bv*[height<={h}][vcodec^=avc1]+ba[ext=m4a]/"
            f"bv*[height<={h}]+ba/"
            f"b[height<={h}]/"
            f"bv*+ba/b")


def download(url: str, on_progress: Callable[[int, Optional[int]], None],
             is_cancelled: Callable[[], bool], audio_only: bool = False) -> dict:
    """Download one permitted YouTube video into a private temp folder on D:.

    Returns {"path", "bytes", "info"} for the merged MP4.  The caller moves
    the file into UPLOADS_DIR and must call ``cleanup(work_dir)``.
    Raises YouTubeRetrievalError / RetrievalCancelled.
    """
    status = retrieval_status()
    if not status["available"]:
        raise YouTubeRetrievalError(f"YouTube retrieval isn't set up: {status['reason']}")
    import yt_dlp

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(str(TEMP_DIR)).free
    if free < FREE_SPACE_MARGIN + 200 * 1024 ** 2:
        raise YouTubeRetrievalError(f"Not enough free space on the storage drive ({free / 1024 ** 3:.1f} GB free).")

    work_dir = TEMP_DIR / f"{TEMP_PREFIX}{uuid.uuid4().hex}"
    work_dir.mkdir(parents=True)
    state = {"done": 0, "total": None, "files": {}}
    lock = threading.Lock()

    def hook(d):
        if is_cancelled():
            raise RetrievalCancelled()
        if d.get("status") in ("downloading", "finished"):
            with lock:
                name = d.get("filename") or "?"
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                state["files"][name] = (d.get("downloaded_bytes") or 0, total)
                done = sum(v[0] for v in state["files"].values())
                totals = [v[1] for v in state["files"].values()]
                tot = sum(t for t in totals if t) or None
                if done > MAX_VIDEO_SIZE:
                    raise YouTubeRetrievalError("The download went over the 2 GB limit and was stopped.")
                if free - done < FREE_SPACE_MARGIN:
                    raise YouTubeRetrievalError("The storage drive is nearly full; the download was stopped.")
            on_progress(done, tot)

    opts = {
        **_base_options(),
        "format": audio_format_selector() if audio_only else format_selector(),
        **({} if audio_only else {"merge_output_format": "mp4"}),
        "outtmpl": {"default": str(work_dir / ("audio.%(ext)s" if audio_only else "video.%(ext)s"))},
        "paths": {"home": str(work_dir), "temp": str(work_dir)},
        "progress_hooks": [hook],
        "max_filesize": MAX_VIDEO_SIZE,
        "overwrites": True,
        "continuedl": False,
        "writethumbnail": False,
        "writesubtitles": False,
        "concurrent_fragment_downloads": 1,   # gentle on RAM and bandwidth
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except RetrievalCancelled:
        cleanup(work_dir)
        raise
    except YouTubeRetrievalError:
        cleanup(work_dir)
        raise
    except yt_dlp.utils.DownloadError as e:
        cleanup(work_dir)
        cause = (getattr(e, "exc_info", None) or (None, None))[1]
        if is_cancelled() or isinstance(cause, RetrievalCancelled):
            raise RetrievalCancelled()
        if isinstance(cause, YouTubeRetrievalError):
            raise cause
        raise YouTubeRetrievalError(friendly_error(str(e)))
    except Exception as e:
        cleanup(work_dir)
        if is_cancelled():
            raise RetrievalCancelled()
        raise YouTubeRetrievalError(friendly_error(str(e)))

    if is_cancelled():
        cleanup(work_dir)
        raise RetrievalCancelled()

    exts = (".m4a", ".webm", ".opus", ".mp4", ".mka") if audio_only else (".mp4", ".mkv", ".webm")
    stem = "audio" if audio_only else "video"
    candidates = [p for p in work_dir.iterdir() if p.is_file() and p.suffix.lower() in exts
                  and ".part" not in p.name and not p.name.endswith((".f", ".temp"))]
    # The merged result is "video.<ext>"; format-specific pieces are "video.f137.mp4"
    merged = [p for p in candidates if p.stem == stem]
    chosen = (merged or candidates or [None])[0]
    if chosen is None:
        cleanup(work_dir)
        raise YouTubeRetrievalError("yt-dlp finished but no video file was produced.")
    return {"path": str(chosen), "bytes": chosen.stat().st_size, "info": summarise(info), "work_dir": str(work_dir)}


def estimate_audio_size(info_formats: list, duration: float) -> Optional[int]:
    auds = [f for f in info_formats or [] if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")]
    def size(f):
        return f.get("filesize") or f.get("filesize_approx") or (int(f["abr"] * 1000 / 8 * duration) if f.get("abr") and duration else 0)
    small = [size(f) for f in auds if f.get("abr") and 40 <= f["abr"] <= 96]
    return min(small or [size(f) for f in auds] or [0]) or None


def section_streams(url: str) -> dict:
    """Fresh stream URLs (they expire after a few hours) for section fetches.

    Returns {"video": {url, headers}, "audio": {url, headers} | None, "height"}.
    Only public, non-DRM HTTPS streams are used.
    """
    status = retrieval_status()
    if not status["available"]:
        raise YouTubeRetrievalError(f"YouTube retrieval isn't set up: {status['reason']}")
    import yt_dlp

    try:
        with yt_dlp.YoutubeDL({**_base_options(), "skip_download": True, "format": section_format_selector()}) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        raise YouTubeRetrievalError(friendly_error(str(e)))
    chosen = info.get("requested_formats") or [info]
    if any(f.get("has_drm") for f in chosen):
        raise YouTubeRetrievalError("This video is DRM-protected. ClipPilot doesn't circumvent DRM.")
    vid = next((f for f in chosen if f.get("vcodec") not in (None, "none")), None)
    aud = next((f for f in chosen if f is not vid and f.get("acodec") not in (None, "none")), None)
    if vid is None or not vid.get("url"):
        raise YouTubeRetrievalError("YouTube didn't offer a seekable video stream for this video.")
    pack = lambda f: {"url": f["url"], "headers": f.get("http_headers") or info.get("http_headers") or {}}
    return {"video": pack(vid), "audio": pack(aud) if aud else None, "height": vid.get("height")}


def _header_args(headers: dict) -> list:
    keep = {k: v for k, v in (headers or {}).items() if k.lower() in ("user-agent", "referer", "origin", "accept-language")}
    if not keep:
        return []
    return ["-headers", "".join(f"{k}: {v}\r\n" for k, v in keep.items())]


def fetch_section(streams: dict, start: float, end: float, out_path: str,
                  is_cancelled: Callable[[], bool] = lambda: False) -> dict:
    """Fetch only [start, end] of the video with FFmpeg HTTP range requests.

    Stream copy (no re-encode).  The copy starts at the keyframe at or before
    ``start``, so the *actual* first timestamp is measured with ``-copyts`` +
    FFprobe instead of assumed; the file is then remuxed to start at zero and
    the measured offset is returned.  Returns {"path", "start", "end", "bytes"}.
    """
    import json
    import subprocess

    from app.config import FFMPEG_EXE, FFPROBE_EXE, MIN_FREE_BYTES, TEMP_SEGMENTS_DIR

    TEMP_SEGMENTS_DIR.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(str(TEMP_SEGMENTS_DIR)).free < MIN_FREE_BYTES + 100 * 1024 ** 2:
        raise YouTubeRetrievalError("Not enough free space on the storage drive to fetch the clip section.")
    tmp = str(TEMP_SEGMENTS_DIR / f"sect_{uuid.uuid4().hex}.mkv")
    dur = max(1.0, end - start)
    cmd = [str(FFMPEG_EXE), "-v", "error", "-nostdin", "-y",
           "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
           *_header_args(streams["video"]["headers"]), "-ss", f"{start:.3f}", "-i", streams["video"]["url"]]
    if streams.get("audio"):
        cmd += ["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
                *_header_args(streams["audio"]["headers"]), "-ss", f"{start:.3f}", "-i", streams["audio"]["url"],
                "-map", "0:v:0", "-map", "1:a:0"]
    else:
        cmd += ["-map", "0:v:0", "-map", "0:a:0?"]
    # -copyts keeps source timestamps so the real first frame can be measured
    cmd += ["-to", f"{end:.3f}", "-c", "copy", "-copyts", "-avoid_negative_ts", "disabled", tmp]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        while True:
            try:
                _, err = proc.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired:
                if is_cancelled():
                    proc.kill()
                    proc.communicate()
                    raise RetrievalCancelled()
        if proc.returncode != 0 or not os.path.exists(tmp):
            raise YouTubeRetrievalError(friendly_error((err or b"").decode("utf-8", "replace")[-400:]
                                                       or "FFmpeg could not fetch the section"))
        probe = subprocess.run([str(FFPROBE_EXE), "-v", "error", "-show_entries", "format=start_time,duration",
                                "-of", "json", tmp], capture_output=True, text=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        fmt = (json.loads(probe.stdout or "{}").get("format") or {})
        # Absolute source time of the earliest packet (the keyframe at/before
        # ``start``); after the remux below this becomes the file's zero.
        offset = float(fmt.get("start_time") or start)
        # Normalise timestamps to zero (stream copy, a few MB) for players/FFmpeg
        r = subprocess.run([str(FFMPEG_EXE), "-v", "error", "-nostdin", "-y", "-i", tmp, "-map", "0",
                            "-c", "copy", "-movflags", "+faststart", "-avoid_negative_ts", "make_zero", out_path],
                           capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0 or not os.path.exists(out_path):
            raise YouTubeRetrievalError("FFmpeg couldn't finalise the clip section.")
        # Usable range = where BOTH picture and sound exist (video may start a
        # few seconds early at its keyframe; audio starts at ``start``).
        p = subprocess.run([str(FFPROBE_EXE), "-v", "error", "-show_entries", "stream=codec_type,start_time,duration",
                            "-of", "json", out_path], capture_output=True, text=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        streams = [s for s in (json.loads(p.stdout or "{}").get("streams") or []) if s.get("duration")]
        if not any(s.get("codec_type") == "video" for s in streams):
            raise YouTubeRetrievalError("The fetched clip section has no video.")
        begins = [float(s.get("start_time") or 0) for s in streams]
        ends = [float(s.get("start_time") or 0) + float(s["duration"]) for s in streams]
        covered_start, covered_end = offset + max(begins), offset + min(ends)
        if covered_end - covered_start <= 0.5:
            raise YouTubeRetrievalError("The fetched clip section is empty.")
        return {"path": out_path, "offset": offset, "start": covered_start, "end": covered_end,
                "bytes": os.path.getsize(out_path)}
    except BaseException:
        if os.path.exists(out_path):
            try:
                os.remove(out_path)
            except OSError:
                pass
        raise
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def cleanup(work_dir) -> None:
    if work_dir and os.path.isdir(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
