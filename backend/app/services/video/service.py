"""Video processing service for ClipPilot AI using FFmpeg.

Probing, audio extraction, cutting, and rendering (crop to aspect,
captions, H.264 encode).
All operations use FFmpeg subprocess execution for safety and efficiency.

Uses configured FFmpeg/FFprobe paths from app.config to support local
bundled FFmpeg without requiring global Windows PATH modification.
"""

import asyncio
import json
import logging
import os
import subprocess
import uuid
from typing import Optional, Tuple, Dict, Any

from app.database import SessionLocal, Clip, Video
from app.config import FFMPEG_EXE, FFPROBE_EXE, EXPORTS_DIR, TEMP_DIR
from app.services.video.subtitles import build_ass

logger = logging.getLogger(__name__)


def _get_ffmpeg_exe() -> str:
    """Get the full path to the FFmpeg executable."""
    return str(FFMPEG_EXE)


def _get_ffprobe_exe() -> str:
    """Get the full path to the FFprobe executable."""
    return str(FFPROBE_EXE)


def _build_ffmpeg_command(
    args: list,
    timeout: int = 300,
) -> list:
    """Build a safe FFmpeg command without shell injection.

    Uses the configured FFmpeg executable path from app.config.
    """
    ffmpeg_path = _get_ffmpeg_exe()
    # Build command with explicit arguments (no shell)
    cmd = [ffmpeg_path] + args
    return cmd


# ------------------------------------------------------------
# Synchronous FFmpeg/FFprobe helpers
# ------------------------------------------------------------
# These are the real implementations. They are called from the background
# worker thread (so they never block the API event loop). The async
# functions below are thin wrappers kept for backwards compatibility.

# Hide the console window FFmpeg would otherwise open on Windows
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class FFmpegError(RuntimeError):
    """Raised when an FFmpeg/FFprobe command fails."""


def _temp_output(final_path: str) -> str:
    """A temp file in TEMP_DIR with the same extension as final_path.
    Outputs are written here and moved into place only when complete, so a
    crash or a disconnected drive never leaves a half-written file behind
    under the final name. TEMP_DIR and the exports/uploads folders are on
    the same drive, so the move is a single atomic rename."""
    ext = os.path.splitext(final_path)[1] or ".tmp"
    return str(TEMP_DIR / f"render_{uuid.uuid4().hex}{ext}")


def _finish_output(tmp_path: str, final_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(final_path)), exist_ok=True)
    os.replace(tmp_path, final_path)


def run_ffmpeg(args: list, timeout: int = 3600, cwd: Optional[str] = None) -> None:
    """Run FFmpeg with the given arguments. Raises FFmpegError on failure.

    Only the tail of stderr is kept, so long jobs don't hold large logs
    in memory.
    """
    cmd = [_get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-y", *args]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=_NO_WINDOW,
            cwd=cwd,
        )
    except subprocess.TimeoutExpired as e:
        raise FFmpegError(f"FFmpeg timed out after {timeout}s") from e
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", errors="replace").strip()[-800:]
        raise FFmpegError(f"FFmpeg failed (exit {proc.returncode}): {tail}")


def probe_video(video_path: str, timeout: int = 60) -> Dict[str, Any]:
    """Inspect a media file with FFprobe.

    Returns dict with duration, width, height, format, has_audio, streams.
    Raises FFmpegError if the file can't be read.
    """
    if not os.path.isfile(video_path):
        raise FFmpegError(f"File not found: {video_path}")

    cmd = [
        _get_ffprobe_exe(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", video_path,
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW
        )
    except subprocess.TimeoutExpired as e:
        raise FFmpegError("FFprobe timed out") from e
    if proc.returncode != 0:
        raise FFmpegError(
            "FFprobe could not read the file: "
            + proc.stderr.decode("utf-8", errors="replace").strip()[-400:]
        )

    info = json.loads(proc.stdout.decode("utf-8", errors="replace") or "{}")
    fmt = info.get("format", {})
    result: Dict[str, Any] = {
        "duration": float(fmt["duration"]) if fmt.get("duration") else None,
        "width": None,
        "height": None,
        "format": fmt.get("format_name"),
        "has_audio": False,
        "streams": [],
    }
    for stream in info.get("streams", []):
        kind = stream.get("codec_type")
        entry = {"type": kind, "codec": stream.get("codec_name")}
        if kind == "video" and stream.get("width") and result["width"] is None:
            result["width"] = int(stream["width"])
            result["height"] = int(stream["height"])
            entry.update(width=result["width"], height=result["height"])
            if result["duration"] is None and stream.get("duration"):
                result["duration"] = float(stream["duration"])
        elif kind == "audio":
            result["has_audio"] = True
            entry.update(
                sample_rate=stream.get("sample_rate"), channels=stream.get("channels")
            )
        result["streams"].append(entry)

    logger.info(
        f"Probed {video_path}: {result['width']}x{result['height']}, "
        f"{result['duration']}s, audio={result['has_audio']}"
    )
    return result


def extract_audio_wav(video_path: str, output_path: str, timeout: int = 3600) -> str:
    """Extract 16 kHz mono 16-bit WAV (the format Whisper expects).

    FFmpeg streams the audio, so memory use stays flat even for long videos.
    """
    run_ffmpeg(
        ["-i", video_path, "-vn", "-sn", "-dn",
         "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", output_path],
        timeout=timeout,
    )
    return output_path


def cut_segment(
    video_path: str,
    start_time: float,
    end_time: float,
    output_path: str,
    timeout: int = 600,
) -> str:
    """Cut [start_time, end_time] without re-encoding (stream copy).

    `-ss` is placed before `-i` so FFmpeg seeks directly instead of
    decoding from the start of the file. Because there is no re-encode,
    the cut begins on the nearest keyframe at or before start_time, so
    the clip may start up to a couple of seconds early. Frame-accurate
    cuts need re-encoding (Phase 2 rendering).
    """
    if end_time <= start_time:
        raise ValueError("end_time must be greater than start_time")
    tmp = _temp_output(output_path)
    try:
        run_ffmpeg(
            ["-ss", f"{start_time:.3f}", "-i", video_path,
             "-t", f"{end_time - start_time:.3f}",
             "-map", "0:v:0?", "-map", "0:a:0?",
             "-c", "copy", "-avoid_negative_ts", "make_zero",
             "-movflags", "+faststart", tmp],
            timeout=timeout,
        )
        _finish_output(tmp, output_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return output_path


# ------------------------------------------------------------
# Async wrappers (kept for compatibility with existing callers)
# ------------------------------------------------------------

async def inspect_video(video_path: str) -> Optional[Dict[str, Any]]:
    """Async wrapper around probe_video. Returns None on failure."""
    try:
        return await asyncio.to_thread(probe_video, video_path)
    except Exception as e:
        logger.error(f"Video inspection error: {e}")
        return None


async def extract_audio(video_path: str, output_path: str, timeout: int = 3600) -> bool:
    """Async wrapper around extract_audio_wav."""
    try:
        await asyncio.to_thread(extract_audio_wav, video_path, output_path, timeout)
        return True
    except Exception as e:
        logger.error(f"Audio extraction error: {e}")
        return False


async def cut_video_segment(
    video_path: str,
    start_time: float,
    end_time: float,
    output_path: str,
    timeout: int = 600,
) -> bool:
    """Async wrapper around cut_segment."""
    try:
        await asyncio.to_thread(
            cut_segment, video_path, start_time, end_time, output_path, timeout
        )
        return True
    except Exception as e:
        logger.error(f"Video segment cut error: {e}")
        return False


# ------------------------------------------------------------
# Encoder selection
# ------------------------------------------------------------
# The bundled FFmpeg is an LGPL build without libx264, so we pick the best
# H.264 encoder that actually works on this machine, testing each once.
# Order: libx264 (if a GPL build is installed) > Intel Quick Sync >
# NVIDIA > AMD > Windows Media Foundation > MPEG-4 Part 2 (last resort).
_ENCODER_CANDIDATES = ["libx264", "h264_qsv", "h264_nvenc", "h264_amf", "h264_mf", "mpeg4"]
_encoder_cache: Optional[str] = None


def detect_encoder() -> str:
    global _encoder_cache
    if _encoder_cache:
        return _encoder_cache
    for enc in _ENCODER_CANDIDATES:
        try:
            run_ffmpeg(
                ["-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=0.4",
                 "-vf", "format=nv12" if enc != "mpeg4" else "format=yuv420p",
                 "-c:v", enc, "-f", "null", "-"],
                timeout=30,
            )
            _encoder_cache = enc
            logger.info(f"Using video encoder: {enc}")
            return enc
        except FFmpegError:
            continue
    raise FFmpegError("No working video encoder found in this FFmpeg build")


# quality -> encoder arguments
def _encoder_args(enc: str, quality: str, height: int) -> list:
    # Bitrates for encoders without a constant-quality mode (scaled to height)
    mbps = {"low": 3, "medium": 6, "high": 10}[quality] * (height / 1920 if height < 1920 else 1)
    if enc == "libx264":
        crf = {"low": 28, "medium": 23, "high": 19}[quality]
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p"]
    if enc == "h264_qsv":
        q = {"low": 30, "medium": 25, "high": 21}[quality]
        return ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", str(q)]
    if enc == "h264_nvenc":
        cq = {"low": 30, "medium": 25, "high": 21}[quality]
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", str(cq), "-b:v", "0"]
    if enc == "mpeg4":
        return ["-c:v", "mpeg4", "-q:v", str({"low": 8, "medium": 5, "high": 3}[quality])]
    # h264_amf / h264_mf: bitrate mode
    return ["-c:v", enc, "-b:v", f"{mbps:.1f}M"]


ASPECT_SIZES = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}


def _crop_scale_filter(aspect: str, out_w: int, out_h: int) -> str:
    """Centre-crop to the target aspect ratio, then scale. Never distorts."""
    num, den = (int(x) for x in aspect.split(":"))
    # crop width = min(iw, ih*num/den), crop height = min(ih, iw*den/num)
    return (
        f"crop='min(iw,ih*{num}/{den})':'min(ih,iw*{den}/{num})',"
        f"scale={out_w}:{out_h}:flags=lanczos,setsar=1"
    )


def render_clip(
    video_path: str,
    start: float,
    end: float,
    output_path: str,
    aspect: str = "9:16",
    quality: str = "medium",
    ass_text: Optional[str] = None,
    work_dir: Optional[str] = None,
    timeout: int = 1800,
) -> str:
    """Frame-accurate render of [start, end]: crop to aspect, scale,
    optionally burn captions, encode H.264 (or best available) + AAC."""
    if end <= start:
        raise ValueError("end must be greater than start")
    out_w, out_h = ASPECT_SIZES[aspect]
    enc = detect_encoder()

    vf = _crop_scale_filter(aspect, out_w, out_h)
    ass_name = None
    if ass_text:
        # Run FFmpeg inside work_dir and refer to the .ass file by a plain
        # relative name: avoids filter-escaping problems with Windows paths
        # (drive colons, spaces in "CLIP PLOTAI").
        ass_name = f"subs_{uuid.uuid4().hex}.ass"
        with open(os.path.join(work_dir, ass_name), "w", encoding="utf-8") as f:
            f.write(ass_text)
        vf += f",subtitles={ass_name}"
    vf += ",format=yuv420p" if enc in ("libx264", "mpeg4") else ",format=nv12"

    tmp = _temp_output(output_path)
    args = [
        "-ss", f"{start:.3f}", "-i", os.path.abspath(video_path),
        "-t", f"{end - start:.3f}",
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", vf,
        "-filter_threads", "2",
        *_encoder_args(enc, quality, out_h),
        "-r", "30",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2",
        "-movflags", "+faststart",
        tmp,
    ]
    try:
        run_ffmpeg(args, timeout=timeout, cwd=work_dir)
        _finish_output(tmp, output_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
        if ass_name:
            try:
                os.remove(os.path.join(work_dir, ass_name))
            except OSError:
                pass
    return output_path


def _safe_name(text: str, limit: int = 50) -> str:
    keep = "".join(c if c.isalnum() or c in " -_" else " " for c in (text or ""))
    return "_".join(keep.split())[:limit] or "clip"


def export_clip(
    clip_id: int,
    aspect: str = "9:16",
    burn_subtitles: bool = True,
    quality: str = "medium",
    caption_options: Optional[dict] = None,
    save_srt: bool = True,
) -> str:
    """Render a clip from the database into EXPORTS_DIR. Returns the path.

    Captions use the clip's edited words if any, otherwise the transcript,
    styled with caption_options (merged over the clip's / default settings).
    A matching .srt caption file is saved next to the MP4 when save_srt."""
    from app.services.captions import caption_options_for, caption_words_for
    from app.services.video.subtitles import caption_cues, to_srt

    db = SessionLocal()
    try:
        clip = db.get(Clip, clip_id)
        if clip is None:
            raise ValueError(f"Clip {clip_id} not found")
        video = db.get(Video, clip.video_id)
        if video is None or not os.path.isfile(video.storage_path):
            raise FileNotFoundError(f"Source video for clip {clip_id} is missing")

        words, segments, _edited = caption_words_for(db, clip)
        ass_text = None
        if burn_subtitles:
            w, h = ASPECT_SIZES[aspect]
            options = caption_options_for(clip, caption_options)
            ass_text = build_ass(clip.start_time, clip.end_time, w, h,
                                 words=words, segments=segments, options=options)

        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        name = f"clip_{clip.id}_{_safe_name(clip.title)}_{aspect.replace(':', 'x')}.mp4"
        output_path = str(EXPORTS_DIR / name)
        render_clip(video.storage_path, clip.start_time, clip.end_time, output_path,
                    aspect=aspect, quality=quality, ass_text=ass_text, work_dir=str(TEMP_DIR))

        if save_srt:
            cues = caption_cues(words, clip.start_time, clip.end_time)
            if cues:
                srt_path = os.path.splitext(output_path)[0] + ".srt"
                tmp = _temp_output(srt_path)
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(to_srt(cues))
                _finish_output(tmp, srt_path)
        return output_path
    finally:
        db.close()
