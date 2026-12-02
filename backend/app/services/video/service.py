"""Video processing service for ClipPilot AI using FFmpeg.

Handles video cutting, resizing, format conversion, and subtitle burning.
All operations use FFmpeg subprocess execution for safety and efficiency.

Uses configured FFmpeg/FFprobe paths from app.config to support local
bundled FFmpeg without requiring global Windows PATH modification.
"""

import asyncio
import logging
import os
import subprocess
import tempfile
from typing import Optional, Tuple, Dict, Any

from app.database import get_db, Clip
from app.config import FFMPEG_EXE, FFPROBE_EXE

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


async def inspect_video(
    video_path: str,
) -> Optional[Dict[str, Any]]:
    """Inspect a video file using FFprobe.

    Extracts duration, resolution, and stream information.

    Args:
        video_path: Path to the video file

    Returns:
        Dict with video info (duration, width, height, format) or None on failure
    """
    ffprobe_path = _get_ffprobe_exe()

    if not os.path.exists(video_path):
        logger.error(f"Video file not found: {video_path}")
        return None

    try:
        cmd = [
            ffprobe_path,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            video_path,
        ]

        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)

        if process.returncode != 0:
            logger.error(f"FFprobe failed: {stderr.decode('utf-8', errors='replace')}")
            return None

        import json
        info = json.loads(stdout.decode("utf-8", errors="replace"))

        # Extract relevant information from the probe result
        result = {
            "duration": None,
            "width": None,
            "height": None,
            "format": None,
            "streams": [],
        }

        # Format-level info
        if "format" in info:
            fmt = info["format"]
            result["duration"] = float(fmt.get("duration", 0)) if fmt.get("duration") else None
            result["format"] = fmt.get("format_name", None)

        # Stream-level info
        if "streams" in info:
            for stream in info["streams"]:
                stream_info = {
                    "type": stream.get("codec_type", None),
                    "codec": stream.get("codec_name", None),
                }
                # Video stream info
                if stream.get("codec_type") == "video":
                    stream_info["width"] = int(stream.get("width", 0)) if stream.get("width") else None
                    stream_info["height"] = int(stream.get("height", 0)) if stream.get("height") else None
                    stream_info["codec_name"] = stream.get("codec_name", None)
                # Audio stream info
                elif stream.get("codec_type") == "audio":
                    stream_info["sample_rate"] = stream.get("sample_rate", None)
                    stream_info["channels"] = stream.get("channels", None)

                result["streams"].append(stream_info)

        # Use video stream dimensions if available
        for stream in result["streams"]:
            if stream.get("width") and stream.get("height"):
                result["width"] = stream["width"]
                result["height"] = stream["height"]
                break

        logger.info(f"Video inspected: {result['width']}x{result['height']}, "
                     f"duration: {result['duration']}s")
        return result

    except asyncio.TimeoutError:
        logger.error("FFprobe inspection timed out")
        return None
    except json.JSONDecodeError as e:
        logger.error(f"FFprobe JSON parse error: {e}")
        return None
    except Exception as e:
        logger.error(f"Video inspection error: {e}")
        return None


async def extract_audio(
    video_path: str,
    output_path: str,
    timeout: int = 60,
) -> bool:
    """Extract audio from video using FFmpeg.

    Args:
        video_path: Path to input video
        output_path: Path for output audio file
        timeout: Timeout in seconds

    Returns:
        True if successful, False otherwise
    """
    cmd = [
        _get_ffmpeg_exe(),
        "-i",
        video_path,
        "-vn",  # No video
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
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
        logger.error(f"Audio extraction timed out for {video_path}")
        return False
    except Exception as e:
        logger.error(f"Audio extraction error: {e}")
        return False


async def cut_video_segment(
    video_path: str,
    start_time: float,
    end_time: float,
    output_path: str,
    timeout: int = 300,
) -> bool:
    """Cut a video segment using FFmpeg.

    Args:
        video_path: Path to input video
        start_time: Start time in seconds
        end_time: End time in seconds
        output_path: Path for output video segment
        timeout: Timeout in seconds

    Returns:
        True if successful, False otherwise
    """
    duration = end_time - start_time

    cmd = [
        _get_ffmpeg_exe(),
        "-i",
        video_path,
        "-ss",
        str(start_time),
        "-t",
        str(duration),
        "-c",
        "copy",  # Fast copy without re-encoding if possible
        "-avoid_overflow",
        "1",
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
        logger.error(f"Video segment cut timed out ({start_time}-{end_time})")
        return False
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


async def export_clip(
    clip_start: float,
    clip_end: float,
    input_video: int,
    output_path: str,
) -> str | None:
    """Export a clip from a video database record.

    Cuts a video segment and exports it as MP4.

    Args:
        clip_start: Start time in seconds
        clip_end: End time in seconds
        input_video: Database ID of the video to export
        output_path: Path for the output MP4 file

    Returns:
        Output path on success, None on failure
    """
    # Get the video record from database
    db = next(get_db())
    try:
        video = db.query(Video).filter(Video.id == input_video).first()
        if not video:
            return None

        # Cut the segment
        success = await cut_video_segment(
            video.original_path,
            clip_start,
            clip_end,
            output_path,
        )
        if success:
            return output_path
        return None
    finally:
        db.close()