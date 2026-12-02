"""Video processing service for ClipPilot AI using FFmpeg.

Handles video cutting, resizing, format conversion, and subtitle burning.
All operations use FFmpeg subprocess execution for safety and efficiency.

Uses configured FFmpeg/FFprobe paths from app.config to support local
bundled FFmpeg without requiring global Windows PATH modification.
"""

import asyncio
import json
import logging
import os
import subprocess
from typing import Optional, Tuple, Dict, Any

from app.database import SessionLocal, Clip, Video
from app.config import FFMPEG_EXE, FFPROBE_EXE, EXPORTS_DIR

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


def run_ffmpeg(args: list, timeout: int = 3600) -> None:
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
    run_ffmpeg(
        ["-ss", f"{start_time:.3f}", "-i", video_path,
         "-t", f"{end_time - start_time:.3f}",
         "-map", "0:v:0?", "-map", "0:a:0?",
         "-c", "copy", "-avoid_negative_ts", "make_zero",
         "-movflags", "+faststart", output_path],
        timeout=timeout,
    )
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


async def resize_video(
    input_path: str,
    output_path: str,
    width: int,
    height: int,
    crop: bool = True,
    timeout: int = 300,
) -> bool:
    """Resize/convert video using FFmpeg.

    Args:
        input_path: Path to input video
        output_path: Path for output video
        width: Target width
        height: Target height
        crop: Whether to crop (True) or add letterbox (False)
        timeout: Timeout in seconds

    Returns:
        True if successful, False otherwise
    """
    if crop:
        # Use intelligent center cropping for vertical conversion
        # Filter: crop=width:height:x:y where x,y is center
        cmd = [
            _get_ffmpeg_exe(),
            "-i",
            input_path,
            "-vf",
            f"crop={width}:{height}:(iw-{width})/2:(ih-{height})/2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-crf",
            "23",
            "-preset",
            "fast",
            "-y",
            output_path,
        ]
    else:
        # Resize with letterboxing
        cmd = [
            _get_ffmpeg_exe(),
            "-i",
            input_path,
            "-vf",
            f"scale={width}:{height}",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-crf",
            "23",
            "-preset",
            "fast",
            "-y",
            output_path,
        ]

    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        return process.returncode == 0
    except asyncio.TimeoutError:
        process.kill()
        logger.error("Video resize timed out")
        return False
    except Exception as e:
        logger.error(f"Video resize error: {e}")
        return False


async def add_subtitles(
    video_path: str,
    subtitle_text: str,
    output_path: str,
    font_size: int = 24,
    position: str = "bottom",
    background: bool = True,
    highlight_words: bool = False,
    timeout: int = 300,
) -> bool:
    """Burn subtitles into video using FFmpeg.

    Args:
        video_path: Path to input video
        subtitle_text: Subtitle text to burn in
        output_path: Path for output video with subtitles
        font_size: Font size
        position: Subtitle position (top, bottom, etc.)
        background: Whether to add background rectangle
        highlight_words: Whether to highlight important words
        timeout: Timeout in seconds

    Returns:
        True if successful, False otherwise
    """
    # Build subtitle filter
    # Using ASS format for better styling
    escape_text = subtitle_text.replace("&", "\\&").replace("\\", "\\\\")

    if background:
        # Add background rectangle
        vf = (
            f"subtitles='{escape_text}':"
            f"fontsize={font_size}:"
            f"force_style='"
            f"BorderStyle=1,"
            f"Outline=2,"
            f"Shadow=1,"
            f"Alignment={_get_alignment(position)},"
            f"BackColor=0x000000,"
            f"TextColor=0xFFFFFF'"
        )
    else:
        vf = (
            f"subtitles='{escape_text}':"
            f"fontsize={font_size}:"
            f"force_style='"
            f"Outline=2,"
            f"Shadow=1,"
            f"Alignment={_get_alignment(position)},"
            f"TextColor=0xFFFFFF'"
        )

    cmd = [
        _get_ffmpeg_exe(),
        "-i",
        video_path,
        "-vf",
        vf,
        "-c:a",
        "copy",
        "-y",
        output_path,
    ]

    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        return process.returncode == 0
    except asyncio.TimeoutError:
        process.kill()
        logger.error("Subtitle burning timed out")
        return False
    except Exception as e:
        logger.error(f"Subtitle burning error: {e}")
        return False


def _get_alignment(position: str) -> int:
    """Get ASS alignment code for position."""
    positions = {
        "top": 8,
        "bottom": 2,
        "middle": 5,
        "top-left": 7,
        "bottom-left": 1,
        "top-right": 9,
        "bottom-right": 3,
    }
    return positions.get(position, 2)


async def export_mp4(
    input_path: str,
    output_path: str,
    resolution: Tuple[int, int] = (1080, 1920),
    timeout: int = 300,
) -> bool:
    """Export video as MP4 with H.264 video and AAC audio.

    Args:
        input_path: Path to input video
        output_path: Path for output MP4
        resolution: Target resolution (width, height)
        timeout: Timeout in seconds

    Returns:
        True if successful, False otherwise
    """
    width, height = resolution

    cmd = [
        _get_ffmpeg_exe(),
        "-i",
        input_path,
        "-vf",
        f"scale={width}:{height}",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        "-crf",
        "23",
        "-preset",
        "fast",
        "-y",
        output_path,
    ]

    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        return process.returncode == 0
    except asyncio.TimeoutError:
        process.kill()
        logger.error("MP4 export timed out")
        return False
    except Exception as e:
        logger.error(f"MP4 export error: {e}")
        return False


def process_clip(
    video_path: str,
    start_time: float,
    end_time: float,
    output_path: str,
    with_subtitles: bool = False,
    subtitle_text: str = "",
) -> bool:
    """Process a clip from a video file.

    Extracts a video segment and optionally adds subtitles.

    Args:
        video_path: Path to the input video file
        start_time: Start time in seconds
        end_time: End time in seconds
        output_path: Path for the output clip file
        with_subtitles: Whether to burn in subtitles
        subtitle_text: Subtitle text to burn in

    Returns:
        True if successful, False otherwise
    """
    # First, cut the video segment using FFmpeg copy mode (fast)
    cut_success = asyncio.run(
        cut_video_segment(
            video_path,
            start_time,
            end_time,
            output_path,
        )
    )
    if not cut_success:
        return False

    # If subtitles are requested, burn them in
    if with_subtitles and subtitle_text:
        subtitle_success = asyncio.run(
            add_subtitles(
                output_path,
                subtitle_text,
                output_path,
                font_size=24,
                position="bottom",
                background=True,
            )
        )
        return subtitle_success

    return True


def export_clip(clip_id: int) -> str:
    """Export a clip from the database to EXPORTS_DIR as MP4.

    Phase 1: stream-copy cut of the source video (no reframing,
    no subtitles; start snaps to the nearest keyframe).
    Returns the output path. Raises on failure.
    """
    db = SessionLocal()
    try:
        clip = db.get(Clip, clip_id)
        if clip is None:
            raise ValueError(f"Clip {clip_id} not found")
        video = db.get(Video, clip.video_id)
        if video is None or not os.path.isfile(video.storage_path):
            raise FileNotFoundError(f"Source video for clip {clip_id} is missing")
        output_path = str(EXPORTS_DIR / f"clip_{clip.id}.mp4")
        cut_segment(video.storage_path, clip.start_time, clip.end_time, output_path)
        return output_path
    finally:
        db.close()
