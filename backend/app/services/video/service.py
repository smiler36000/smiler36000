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
from typing import Optional, Tuple, Dict, Any, List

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
        "fps": None,
        "streams": [],
    }
    for stream in info.get("streams", []):
        kind = stream.get("codec_type")
        entry = {"type": kind, "codec": stream.get("codec_name")}
        if kind == "video" and stream.get("width") and result["width"] is None:
            result["width"] = int(stream["width"])
            result["height"] = int(stream["height"])
            entry.update(width=result["width"], height=result["height"])
            try:
                num, den = (stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1").split("/")
                result["fps"] = float(num) / float(den) if float(den) else None
            except (ValueError, ZeroDivisionError):
                result["fps"] = None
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


def _crop_box(src_w: int, src_h: int, num: int, den: int, zoom: float = 1.0) -> tuple:
    """Largest crop of aspect num:den inside the source (optionally zoomed in), even sizes."""
    cw = min(src_w, src_h * num / den) / zoom
    ch = min(src_h, src_w * den / num) / zoom
    return int(cw) // 2 * 2, int(ch) // 2 * 2


def _reframe_graph(aspect: str, out_w: int, out_h: int, reframe: Optional[dict], work_dir: Optional[str],
                   src_label: str = "[0:v]", fps: float = 30.0):
    """Filter graph from [0:v] to [base] for the chosen reframing.

    reframe = None / {"mode": "center"}           centre crop (original behaviour)
              {"mode": "follow", "path": [(t, cx)], "src": (w, h)}
              {"mode": "split", "left": (cx, cy), "right": (cx, cy), "src": (w, h)}   9:16 only
    Returns (graph, files_to_delete)."""
    mode = (reframe or {}).get("mode", "center")
    if mode == "center" or not reframe.get("src"):
        return f"{src_label}{_crop_scale_filter(aspect, out_w, out_h)}[base]", []
    src_w, src_h = reframe["src"]
    num, den = (int(x) for x in aspect.split(":"))

    if mode == "split":
        # Two stacked halves, each centred on one person (top = left person)
        half_h = out_h // 2
        cw, ch = _crop_box(src_w, src_h, out_w, half_h, zoom=1.15)
        parts = []
        for (cx, cy) in (reframe["left"], reframe["right"]):
            x = int(min(max(cx * src_w - cw / 2, 0), src_w - cw))
            y = int(min(max(cy * src_h - ch * 0.45, 0), src_h - ch))
            parts.append(f"crop={cw}:{ch}:{x}:{y},scale={out_w}:{half_h}:flags=lanczos,setsar=1")
        return (f"{src_label}split=2[t][b];[t]{parts[0]}[top];[b]{parts[1]}[bot];"
                f"[top][bot]vstack=inputs=2[base]"), []

    # follow: crop x changes every output frame (sendcmd), y centred
    cw, ch = _crop_box(src_w, src_h, num, den)
    y = (src_h - ch) // 2
    path = reframe.get("path") or [(0.0, 0.5)]
    fps = float(fps or 30.0)
    duration = reframe.get("duration") or (path[-1][0] + 1.0)
    lines, k = [], 0
    n_frames = int(duration * fps) + 2
    for i in range(n_frames):
        t = i / fps
        while k + 1 < len(path) and path[k + 1][0] <= t:
            k += 1
        if k + 1 < len(path) and path[k + 1][0] > path[k][0]:
            t0, x0 = path[k]
            t1, x1 = path[k + 1]
            cx = x0 + (x1 - x0) * max(0.0, min(1.0, (t - t0) / (t1 - t0)))
        else:
            cx = path[k][1]
        x = int(min(max(cx * src_w - cw / 2, 0), src_w - cw))
        lines.append(f"{t:.3f} crop@rf x {x};")
    cmd_name = f"reframe_{uuid.uuid4().hex}.cmd"
    with open(os.path.join(work_dir, cmd_name), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    x0 = int(min(max(path[0][1] * src_w - cw / 2, 0), src_w - cw))
    graph = (f"{src_label}sendcmd=f={cmd_name},crop@rf=w={cw}:h={ch}:x={x0}:y={y},"
             f"scale={out_w}:{out_h}:flags=lanczos,setsar=1[base]")
    return graph, [os.path.join(work_dir, cmd_name)]


TARGET_LUFS = -14


def measure_loudness(video_path: str, start: float, end: float) -> Optional[Dict[str, str]]:
    """Loudness of [start, end] (audio only, fast). Returns loudnorm's measured
    values, or None if it couldn't be measured (e.g. silence)."""
    cmd = [_get_ffmpeg_exe(), "-hide_banner", "-nostdin", "-ss", f"{start:.3f}", "-i", video_path,
           "-t", f"{end - start:.3f}", "-vn",
           "-af", f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=_NO_WINDOW)
        text = proc.stderr.decode("utf-8", errors="replace")
        blob = text[text.rindex("{"): text.rindex("}") + 1]
        data = json.loads(blob)
        if float(data["input_i"]) < -60:      # near-silent: nothing sensible to normalise
            return None
        return {k: data[k] for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")}
    except Exception as e:
        logger.info(f"Loudness measurement skipped: {e}")
        return None


def _cut_graph(segments: List[tuple], has_audio: bool) -> str:
    """Keep only `segments` (clip-relative seconds) and join them: [cv] (+ [ca]).
    A 10 ms audio fade at each joint avoids clicks."""
    n = len(segments)
    parts = [f"[0:v]split={n}" + "".join(f"[vs{i}]" for i in range(n))]
    if has_audio:
        parts.append(f"[0:a]asplit={n}" + "".join(f"[as{i}]" for i in range(n)))
    joins = []
    for i, (a, b) in enumerate(segments):
        parts.append(f"[vs{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}]")
        joins.append(f"[v{i}]")
        if has_audio:
            fade_out = max(0.0, (b - a) - 0.01)
            parts.append(f"[as{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,"
                         f"afade=t=in:d=0.01,afade=t=out:st={fade_out:.3f}:d=0.01[a{i}]")
            joins.append(f"[a{i}]")
    parts.append("".join(joins) + f"concat=n={n}:v=1:a={1 if has_audio else 0}[cv]" + ("[ca]" if has_audio else ""))
    return ";".join(parts)


def output_size(aspect: str, resolution: str = "1080") -> tuple:
    """Output frame size: 1080p (1080x1920 etc.) or 720p (720x1280 etc.)."""
    w, h = ASPECT_SIZES[aspect]
    if str(resolution) == "720":
        return w * 2 // 3, h * 2 // 3
    return w, h


def output_fps(requested: Optional[int], source_fps: Optional[float]) -> int:
    """60 fps only when the source really has about 50 fps or more; otherwise
    30 (a 30 fps source exported at 60 would just repeat every frame)."""
    if int(requested or 30) >= 60 and source_fps and source_fps >= 49.5:
        return 60
    return 30


def _loudnorm_filter(m: Optional[Dict[str, str]]) -> str:
    if m:
        return (f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
                f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    return f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11"


def _logo_graph(logo: dict, idx: int, out_w: int, in_label: str) -> str:
    """Overlay a (transparent) logo in a corner: size and margin are % of the width."""
    lw = max(16, int(out_w * float(logo.get("size", 18)) / 100) // 2 * 2)
    margin = int(out_w * float(logo.get("margin", 4)) / 100)
    pos = logo.get("position", "top-right")
    x = f"{margin}" if pos.endswith("left") else f"W-w-{margin}"
    y = f"{margin}" if pos.startswith("top") else f"H-h-{margin}"
    opacity = min(1.0, max(0.1, float(logo.get("opacity", 0.85))))
    return (f"[{idx}:v]scale={lw}:-1:flags=lanczos,format=rgba,colorchannelmixer=aa={opacity:.2f}[logo];"
            f"{in_label}[logo]overlay=x={x}:y={y}:shortest=1:format=auto[branded]")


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
    reframe: Optional[dict] = None,
    segments: Optional[List[tuple]] = None,
    normalize_audio: bool = False,
    resolution: str = "1080",
    fps_out: int = 30,
    brand: Optional[dict] = None,
    music: Optional[dict] = None,
    fades: bool = False,
) -> str:
    """Frame-accurate render of [start, end].

    music = {"path": audio file, "volume": 0.05-0.5} mixes a looping music
    bed under the speech (user-supplied files only); fades adds a short fade
    in/out of picture and sound.

    Optional steps, in order: keep only `segments` (pause/filler removal,
    clip-relative seconds), crop (centre / follow a face / two-person split),
    scale, burn captions (ass_text must already use the output timeline),
    overlay a logo, add an intro/outro (brand = brand.render_options()),
    encode H.264 (or best available) + AAC, normalise loudness to about -14 LUFS.
    """
    if end <= start:
        raise ValueError("end must be greater than start")
    out_w, out_h = output_size(aspect, resolution)
    fps_out = 60 if int(fps_out) >= 60 else 30
    enc = detect_encoder()
    work_dir = work_dir or str(TEMP_DIR)
    info = probe_video(video_path)
    has_audio = bool(info.get("has_audio"))
    fps = info.get("fps") if info.get("fps") and 5 <= info["fps"] <= 120 else 30.0
    brand = brand or {}
    logo = brand.get("logo")
    bumpers = [(slot, brand[slot]) for slot in ("intro", "outro") if brand.get(slot)]

    graph_parts = []
    v_label, a_label = "[0:v]", "[0:a]" if has_audio else None
    duration = end - start
    main_len = duration
    if segments and not (len(segments) == 1 and segments[0][0] <= 0.001 and segments[0][1] >= duration - 0.001):
        # Snap cut points to the source frame grid so every kept piece has
        # exactly the same video and audio length: no lip-sync drift, however
        # many cuts there are.
        snapped = []
        for a, b in segments:
            a2, b2 = round(a * fps) / fps, round(b * fps) / fps
            if b2 - a2 >= 1 / fps:
                snapped.append((a2, b2))
        segments = snapped or [(0.0, duration)]
        main_len = sum(b - a for a, b in segments)
        graph_parts.append(_cut_graph(segments, has_audio))
        v_label, a_label = "[cv]", ("[ca]" if has_audio else None)

    rgraph, temp_files = _reframe_graph(aspect, out_w, out_h, reframe, work_dir, src_label=v_label, fps=fps_out)
    graph_parts.append(rgraph)
    label = "[base]"
    if ass_text:
        # Run FFmpeg inside work_dir and refer to the .ass file by a plain
        # relative name: avoids filter-escaping problems with Windows paths
        # (drive colons, spaces in "CLIP PLOTAI").
        ass_name = f"subs_{uuid.uuid4().hex}.ass"
        with open(os.path.join(work_dir, ass_name), "w", encoding="utf-8") as f:
            f.write(ass_text)
        temp_files.append(os.path.join(work_dir, ass_name))
        from app.services.fonts import fontsdir_for
        # fontsdir: the free fonts bundled with ClipPilot (Anton, Poppins...)
        graph_parts.append(f"{label}subtitles={ass_name}:fontsdir='{fontsdir_for(work_dir)}'[subbed]")
        label = "[subbed]"

    extra_inputs: List[str] = []
    next_idx = 1
    if logo:
        extra_inputs += ["-loop", "1", "-i", os.path.abspath(logo["path"])]
        graph_parts.append(_logo_graph(logo, next_idx, out_w, label))
        label = "[branded]"
        next_idx += 1

    pix = "yuv420p" if enc in ("libx264", "mpeg4") else "nv12"
    if fades and main_len > 1.0:
        graph_parts.append(f"{label}fade=t=in:st=0:d=0.3,fade=t=out:st={max(0.0, main_len - 0.35):.3f}:d=0.35[faded]")
        label = "[faded]"
    main_audio = None   # filter label of the finished main audio, if any
    if has_audio:
        if normalize_audio:
            # Two-pass EBU R128 normalisation to -14 LUFS (typical for social
            # video): pass 1 measures the clip's audio, pass 2 applies an
            # exact linear gain (falls back to one-pass if measuring fails).
            graph_parts.append(f"{a_label}{_loudnorm_filter(measure_loudness(video_path, start, end))},aresample=48000[a]")
            main_audio = "[a]"
        else:
            main_audio = a_label
        fmt = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        if music and music.get("path") and os.path.isfile(music["path"]):
            idx = next_idx
            next_idx += 1
            extra_inputs += ["-stream_loop", "-1", "-i", os.path.abspath(music["path"])]
            vol = max(0.02, min(0.6, float(music.get("volume", 0.15))))
            graph_parts.append(f"[{idx}:a]volume={vol:.3f},{fmt}[mus]")
            graph_parts.append(f"{main_audio}{fmt}[mainfmt]")
            graph_parts.append("[mainfmt][mus]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[mixed]")
            main_audio = "[mixed]"
        if fades and main_len > 1.0:
            graph_parts.append(f"{main_audio}afade=t=in:st=0:d=0.3,"
                               f"afade=t=out:st={max(0.0, main_len - 0.35):.3f}:d=0.35[afaded]")
            main_audio = "[afaded]"

    if not bumpers:
        graph_parts.append(f"{label}fps={fps_out},format={pix}[v]")
        if main_audio and main_audio != "[0:a]":
            audio_map = ["-map", main_audio]
        elif main_audio:
            audio_map = ["-map", "0:a:0"]
        else:
            audio_map = []
    else:
        # Intro / outro: scaled to fit (letterboxed, never stretched), same
        # frame rate and audio format as the clip, then joined with concat.
        need_audio = has_audio or any(b.get("has_audio") for _s, b in bumpers)
        pieces = {}
        for slot, b in bumpers:
            idx = next_idx
            next_idx += 1
            extra_inputs += ["-i", os.path.abspath(b["path"])]
            d = float(b["duration"])
            graph_parts.append(
                f"[{idx}:v]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps_out},"
                f"trim=duration={d:.3f},setpts=PTS-STARTPTS,format=yuv420p[{slot}v]")
            if need_audio:
                if b.get("has_audio"):
                    norm = (_loudnorm_filter(measure_loudness(b["path"], 0.0, d)) + ",") if normalize_audio else ""
                    src = f"[{idx}:a]{norm}"
                else:
                    src = "anullsrc=r=48000:cl=stereo,"
                # Pad/trim by sample count, not timestamps: some FFmpeg versions'
                # loudnorm (6.1) leaves timestamps ahead of the samples, which made a
                # timestamp-based trim cut the bumper short and the clip's audio early.
                n = int(round(d * 48000))
                graph_parts.append(f"{src}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                                   f"apad=whole_len={n},atrim=end_sample={n},asetpts=N/SR/TB[{slot}a]")
            pieces[slot] = (f"[{slot}v]", f"[{slot}a]" if need_audio else "")
        graph_parts.append(f"{label}fps={fps_out},format=yuv420p[mainv]")
        if need_audio:
            src = main_audio if main_audio else "anullsrc=r=48000:cl=stereo,"
            graph_parts.append(f"{src}aresample=48000,"
                               f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
                               f"apad,atrim=duration={main_len:.3f},asetpts=PTS-STARTPTS[maina]")
        order = [pieces["intro"]] if "intro" in pieces else []
        order.append(("[mainv]", "[maina]" if need_audio else ""))
        if "outro" in pieces:
            order.append(pieces["outro"])
        joined = "".join(v + a for v, a in order)
        graph_parts.append(f"{joined}concat=n={len(order)}:v=1:a={1 if need_audio else 0}[catv]"
                           + ("[cata]" if need_audio else ""))
        graph_parts.append(f"[catv]format={pix}[v]")
        audio_map = ["-map", "[cata]"] if need_audio else []

    tmp = _temp_output(output_path)
    args = [
        # -t as an INPUT option: limits only the source clip, so an
        # intro/outro can make the output longer than the clip itself.
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", os.path.abspath(video_path),
        *extra_inputs,
        "-filter_complex", ";".join(graph_parts),
        "-map", "[v]", *audio_map,
        "-filter_threads", "2",
        *_encoder_args(enc, quality, out_h),
        "-r", str(fps_out),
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
        for f in temp_files:
            try:
                os.remove(f)
            except OSError:
                pass
    return output_path


def _music_input(music: Optional[dict]) -> Optional[dict]:
    """{"upload": id, "volume"} -> {"path", "volume"}; only files the user added."""
    if not music or not music.get("upload"):
        return None
    from app.config import MUSIC_DIR
    name = str(music["upload"])
    if not all(c.isalnum() or c in "._-" for c in name) or ".." in name:
        raise ValueError("Invalid music file id")
    path = MUSIC_DIR / name
    if not path.is_file():
        raise FileNotFoundError("The background music file is no longer available; add it again.")
    return {"path": str(path), "volume": music.get("volume", 0.15)}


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
    reframe_mode: str = "center",
    tighten: Optional[dict] = None,
    normalize_audio: bool = False,
    resolution: str = "1080",
    fps: int = 30,
    brand_kit_id: Optional[str] = None,
    output_path: Optional[str] = None,
    save_vtt: bool = False,
    save_txt: bool = True,
    music: Optional[dict] = None,
    fades: bool = False,
) -> str:
    """Render a clip from the database into EXPORTS_DIR (or output_path). Returns the path.

    resolution "1080"/"720"; fps 30/60 (60 only if the source has ~50+ fps);
    brand_kit_id adds that kit's logo, intro/outro and caption colours.

    Captions use the clip's edited words if any, otherwise the transcript,
    styled with caption_options (merged over the clip's / default settings).
    A matching .srt caption file is saved next to the MP4 when save_srt."""
    from app.services.captions import caption_options_for, caption_words_for
    from app.services.video.subtitles import caption_cues, to_srt, to_vtt

    db = SessionLocal()
    try:
        clip = db.get(Clip, clip_id)
        if clip is None:
            raise ValueError(f"Clip {clip_id} not found")
        video = db.get(Video, clip.video_id)
        if video is None:
            raise FileNotFoundError(f"Source video for clip {clip_id} is missing")
        from app.services.media_source import resolve
        # Audio-first videos: the clip's section (fetched now if needed)
        src = resolve(db, video, clip.start_time, clip.end_time)
        import shutil as _sh
        from app.config import MIN_FREE_BYTES
        if _sh.disk_usage(str(EXPORTS_DIR.parent)).free < MIN_FREE_BYTES:
            raise RuntimeError("Not enough free space on the storage drive to export (keep at least 1 GB free).")

        from app.services.captions import transcript_for
        from app.services.video.tighten import TightenOptions, TimeMap, plan_cuts, remap_path, remap_words

        words, segments, _edited = caption_words_for(db, clip)

        # Pause/filler removal: plan kept parts, then re-time captions and the
        # crop path onto the shortened clip so everything stays in sync.
        t_opts = TightenOptions.from_dict(tighten)
        keep, _stats = [(0.0, clip.end_time - clip.start_time)], None
        if t_opts.active:
            t = transcript_for(db, clip)
            keep, _stats = plan_cuts(words, clip.start_time, clip.end_time, t_opts,
                                     envelope=(t.audio_features if t else None))
        tmap = TimeMap(keep)
        out_words = remap_words(words, clip.start_time, tmap)   # times start at 0
        out_len = tmap.duration

        from app.services import brand as brand_store

        kit = brand_store.get_kit(brand_kit_id)
        if brand_kit_id and kit is None:
            raise ValueError("The selected brand kit no longer exists")
        if kit is not None:
            from app.database import Project
            owner = db.query(Project.owner_id).filter(Project.id == clip.project_id).scalar()
            if owner is not None and brand_store.kit_owner(kit) != owner:
                logger.info(f"Clip {clip_id}: brand kit {brand_kit_id} belongs to another account; rendering without it")
                kit = None
        fps_out = output_fps(fps, probe_video(src.path).get("fps"))

        ass_text = None
        if burn_subtitles:
            w, h = output_size(aspect, resolution)
            # Brand colours (when the kit has them switched on) win over the
            # clip's own caption colours.
            options = caption_options_for(clip, {**(caption_options or {}), **brand_store.caption_colors(kit)})
            ass_text = build_ass(0.0, out_len, w, h, words=out_words,
                                 segments=None if out_words else segments, options=options)

        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        variant = ("_720p" if str(resolution) == "720" else "") + ("_60fps" if fps_out == 60 else "")
        name = f"clip_{clip.id}_{_safe_name(clip.title)}_{aspect.replace(':', 'x')}{variant}.mp4"
        output_path = output_path or str(EXPORTS_DIR / name)
        from app.services.reframing import plan as plan_reframe

        reframe, _info = plan_reframe(db, clip, video, aspect, reframe_mode)
        if reframe and reframe.get("mode") == "follow" and len(keep) > 1:
            reframe = {**reframe, "path": remap_path(reframe["path"], tmap), "duration": out_len}
        render_clip(src.path, src.local(clip.start_time), src.local(clip.end_time), output_path,
                    aspect=aspect, quality=quality, ass_text=ass_text, work_dir=str(TEMP_DIR),
                    reframe=reframe, segments=keep, normalize_audio=normalize_audio,
                    resolution=resolution, fps_out=fps_out, brand=brand_store.render_options(kit),
                    music=_music_input(music), fades=fades)

        meta = clip.social_metadata or {}
        if save_txt and (meta.get("description") or meta.get("hashtags")):
            txt_path = os.path.splitext(output_path)[0] + ".txt"
            tmp_txt = _temp_output(txt_path)
            with open(tmp_txt, "w", encoding="utf-8") as f:
                f.write((clip.title or "") + "\n\n")
                if meta.get("description"):
                    f.write(meta["description"] + "\n\n")
                if meta.get("hashtags"):
                    f.write(" ".join(meta["hashtags"]) + "\n")
            _finish_output(tmp_txt, txt_path)

        # Caption files use the exported timeline (after any pause removal)
        cues = caption_cues(out_words, 0.0, out_len) if (save_srt or save_vtt) else []
        for wanted, ext, fn in ((save_srt, ".srt", to_srt), (save_vtt, ".vtt", to_vtt)):
            if wanted and cues:
                cap_path = os.path.splitext(output_path)[0] + ext
                tmp = _temp_output(cap_path)
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(fn(cues))
                _finish_output(tmp, cap_path)
        return output_path
    finally:
        db.close()
