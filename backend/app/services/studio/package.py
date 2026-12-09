"""Creator Studio: per-clip state and the "Prepare for YouTube" package.

The package is a folder on D: (ClipPilotData/exports/youtube/...) holding
everything needed for a *manual* upload in YouTube Studio:

    video.mp4         H.264 + AAC, preset size (Shorts 1080x1920, Standard 1920x1080, Square 1080x1080)
    thumbnail.jpg     1280x720 (under YouTube's 2 MB limit)
    title.txt  description.txt  tags.txt  hashtags.txt
    captions.srt  captions.vtt   (timed to the exported video)
    metadata.json     everything above in one file
    UPLOAD_CHECKLIST.txt

ClipPilot never uploads or publishes anything: there is no YouTube API
connection.  The folder is ready for the user to upload themselves.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from app.config import EXPORTS_DIR

logger = logging.getLogger(__name__)

PACKAGES_DIR = EXPORTS_DIR / "youtube"

PRESETS = {
    "shorts": {"label": "YouTube Shorts", "aspect": "9:16", "size": (1080, 1920)},
    "standard": {"label": "Standard video", "aspect": "16:9", "size": (1920, 1080)},
    "square": {"label": "Square", "aspect": "1:1", "size": (1080, 1080)},
}
SHORTS_MAX_SECONDS = 180          # YouTube Shorts accepts up to 3 minutes
THUMB_MAX_BYTES = 2 * 1024 * 1024  # YouTube custom thumbnail limit
TITLE_MAX = 100                    # YouTube title limit
DESCRIPTION_MAX = 5000             # YouTube description limit
TAGS_MAX_CHARS = 500               # YouTube tags limit (all tags together)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- text / source

def clip_text(db, clip) -> str:
    from app.services.captions import caption_words_for, words_in_clip
    words, _s, _e = caption_words_for(db, clip)
    return " ".join(w["word"] for w in words_in_clip(words, clip.start_time, clip.end_time)).strip()


def video_text(db, clip) -> str:
    from app.services.captions import transcript_for
    t = transcript_for(db, clip)
    return (t.text or "") if t else ""


def source_info(db, clip) -> Dict[str, Any]:
    """Only what ClipPilot actually stored about where the video came from."""
    from app.database import Project
    p = db.get(Project, clip.project_id)
    if p is None or not p.source_url:
        return {}
    return {"url": p.source_url, "title": p.source_title, "type": p.source_type}


def run_analysis(db, clip) -> Dict[str, Any]:
    from app.services.studio.analysis import analyse
    text = clip_text(db, clip)
    if not text:
        raise ValueError("No speech in this clip, so there is nothing to analyse.")
    result = analyse(text, video_text(db, clip), source_info(db, clip))
    result["generated_at"] = _now()
    state = dict(clip.studio or {})
    state["generated"] = result
    sel = dict(state.get("selected") or {})
    # Fill only what the user hasn't chosen yet; never overwrite their edits
    defaults = {
        "title_shorts": (result["titles_shorts"] or [clip.title or ""])[0],
        "title_long": (result["titles_long"] or [clip.title or ""])[0],
        "description": result["description"],
        "tags": result["tags"],
        "hashtags": result["hashtags"],
        "thumbnail_text": (result["thumbnail_texts"] or [""])[0],
    }
    for k, v in defaults.items():
        if not sel.get(k):
            sel[k] = v
    state["selected"] = sel
    clip.studio = state
    db.commit()
    return state


def clean_tags(tags) -> list:
    out, total = [], 0
    for t in tags or []:
        t = " ".join(str(t).replace(",", " ").split())[:100]
        if not t or t.lower() in (x.lower() for x in out):
            continue
        if total + len(t) + 1 > TAGS_MAX_CHARS:
            break
        out.append(t)
        total += len(t) + 1
    return out


def clean_hashtags(tags) -> list:
    out = []
    for t in tags or []:
        t = "#" + "".join(ch for ch in str(t) if ch.isalnum() or ch == "_")
        if len(t) > 1 and t.lower() not in (x.lower() for x in out):
            out.append(t[:50])
    return out[:15]


def save_selection(db, clip, data: Dict[str, Any]) -> Dict[str, Any]:
    state = dict(clip.studio or {})
    sel = dict(state.get("selected") or {})
    for k in ("title_shorts", "title_long", "thumbnail_text"):
        if data.get(k) is not None:
            sel[k] = " ".join(str(data[k]).split())[:TITLE_MAX]
    if data.get("description") is not None:
        sel["description"] = str(data["description"]).strip()[:DESCRIPTION_MAX]
    if data.get("tags") is not None:
        sel["tags"] = clean_tags(data["tags"])
    if data.get("hashtags") is not None:
        sel["hashtags"] = clean_hashtags(data["hashtags"])
    sel["edited_at"] = _now()
    state["selected"] = sel
    clip.studio = state
    db.commit()
    return state


# ---------------------------------------------------------------- thumbnails

def auto_thumbnail_spec(db, clip, video, style: str = "bold", text: Optional[str] = None,
                        frame: Optional[str] = None) -> Dict[str, Any]:
    """Best real frame + real words from the transcript, in the chosen style."""
    from PIL import Image
    from app.services.studio import thumbnails as th

    cands = th.candidate_frames(db, clip, video)
    if frame:
        pick = next((c for c in cands if c["file"] == frame), None)
        if pick is None:
            p = th.frame_path(clip.id, frame)
            if not p.is_file():
                raise th.ThumbnailError("That frame is no longer available.")
            pick = {"file": frame, "time": None, **th.score_frame(p)}
    else:
        pick = max(cands, key=lambda c: c["score"])
    if text is None:
        sel = (clip.studio or {}).get("selected") or {}
        gen = (clip.studio or {}).get("generated") or {}
        text = sel.get("thumbnail_text") or (gen.get("thumbnail_texts") or [""])[0]
        if not text:
            from app.services.studio.analysis import analyse
            ct = clip_text(db, clip)
            text = (analyse(ct, video_text(db, clip)).get("thumbnail_texts") or [""])[0] if ct else ""
    topic = ((clip.studio or {}).get("generated") or {}).get("analysis", {}).get("main_topic", "")
    with Image.open(th.frame_path(clip.id, pick["file"])) as im:
        size = im.size
    spec = th.style_spec(style, pick["file"], pick.get("time"), text or "", pick.get("faces"), topic, size)
    return spec


def thumbnail_bytes(spec: Dict[str, Any], clip_id: int, fmt: str = "jpg"):
    """Final thumbnail bytes; JPEGs are kept under YouTube's 2 MB limit."""
    from app.services.studio import thumbnails as th
    img, warnings = th.render(spec, clip_id)
    if fmt == "png":
        data, mime = th.encode(img, "png")
        if len(data) > THUMB_MAX_BYTES:
            warnings.append("This PNG is over YouTube's 2 MB thumbnail limit; use JPG instead.")
        return data, mime, warnings
    for q in (92, 85, 78, 70):
        data, mime = th.encode(img, "jpg", quality=q)
        if len(data) <= THUMB_MAX_BYTES:
            break
    return data, mime, warnings


# ---------------------------------------------------------------- package job

def package_folder_name(clip) -> str:
    from app.services.video.service import _safe_name
    return f"clip_{clip.id}_{_safe_name(clip.title, 40)}_{datetime.now():%Y%m%d-%H%M%S}"


def _write(path: str, text: str) -> None:
    tmp = path + ".part"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _checklist(preset: str, files: Dict[str, str], duration: float, warnings: list) -> str:
    lines = [
        "ClipPilot AI - YouTube upload checklist",
        "=======================================",
        "",
        "ClipPilot did NOT upload or publish anything. Upload these files yourself in",
        "YouTube Studio (studio.youtube.com > Create > Upload videos).",
        "",
        f"Preset: {PRESETS[preset]['label']} ({PRESETS[preset]['size'][0]}x{PRESETS[preset]['size'][1]}, H.264 + AAC)",
        f"Length: {duration:.1f} s",
        "",
        "[ ] 1. Upload video.mp4",
        "[ ] 2. Paste title.txt into Title",
        "[ ] 3. Paste description.txt into Description (replace [Add your links here])",
        "[ ] 4. Thumbnail: upload thumbnail.jpg (custom thumbnails need a verified account;",
        "       Shorts thumbnails are chosen in the YouTube mobile app)",
        "[ ] 5. Show more > Tags: paste tags.txt",
        "[ ] 6. Subtitles: upload captions.srt (or captions.vtt)",
        "[ ] 7. Check 'Altered or synthetic content', audience (made for kids) and visibility",
        "[ ] 8. Make sure you own or have permission to publish this footage",
    ]
    if preset == "shorts":
        lines.append("")
        lines.append("Shorts: vertical videos up to 3 minutes are classified as Shorts automatically.")
    if warnings:
        lines += ["", "Notes:"] + [f"- {w}" for w in warnings]
    lines += ["", "Files:"] + [f"- {name}" for name in sorted(files)]
    return "\n".join(lines) + "\n"


def run_package_job(package_id: int, cancel: threading.Event) -> None:
    from app.database import Clip, SessionLocal, Video, YouTubePackage
    from app.services.video.service import export_clip
    from app.utils.job_manager import utcnow

    db = SessionLocal()
    folder = None
    try:
        pkg = db.get(YouTubePackage, package_id)
        if pkg is None:
            return

        def step(progress: int, message: str) -> None:
            if cancel.is_set():
                raise InterruptedError("Cancelled by user")
            pkg.status, pkg.progress, pkg.message = "processing", progress, message
            db.commit()

        clip = db.get(Clip, pkg.clip_id)
        video = db.get(Video, clip.video_id) if clip else None
        if clip is None or video is None:
            raise ValueError("The clip or its video no longer exists.")
        opts = dict(pkg.options or {})
        preset = pkg.preset if pkg.preset in PRESETS else "shorts"
        warnings = []
        duration = clip.end_time - clip.start_time
        if preset == "shorts" and duration > SHORTS_MAX_SECONDS:
            warnings.append(f"This clip is {duration:.0f} s; YouTube only treats vertical videos up to "
                            f"{SHORTS_MAX_SECONDS} s as Shorts.")

        step(5, "Preparing text")
        state = clip.studio or {}
        if not state.get("selected"):
            state = run_analysis(db, clip)
        sel = state.get("selected") or {}
        title = (sel.get("title_shorts") if preset == "shorts" else sel.get("title_long")) or clip.title or "Untitled clip"
        title = title[:TITLE_MAX]
        hashtags = clean_hashtags(sel.get("hashtags") or [])
        description = (sel.get("description") or "").strip()
        if preset == "shorts" and "#shorts" not in description.lower():
            description = (description + "\n\n#Shorts").strip()
        tags = clean_tags(sel.get("tags") or [])

        PACKAGES_DIR.mkdir(parents=True, exist_ok=True)
        folder = str(PACKAGES_DIR / package_folder_name(clip))
        os.makedirs(folder, exist_ok=True)
        pkg.folder = folder
        step(10, "Rendering video (this is the slow part)")
        video_path = os.path.join(folder, "video.mp4")
        export_clip(
            clip.id, aspect=PRESETS[preset]["aspect"], burn_subtitles=bool(opts.get("burn_captions", True)),
            quality=opts.get("quality") or "high", caption_options=opts.get("captions"),
            reframe_mode=opts.get("reframe") or "auto", tighten=opts.get("tighten"),
            normalize_audio=bool(opts.get("normalize_audio", True)), resolution="1080", fps=30,
            brand_kit_id=opts.get("brand_kit_id", ""), output_path=video_path,
            save_srt=True, save_vtt=True, save_txt=False,
        )
        from app.services.video.service import probe_video
        probe = probe_video(video_path)
        codecs = {s["type"]: s.get("codec") for s in probe.get("streams", [])}
        if codecs.get("video") != "h264" or (probe.get("has_audio") and codecs.get("audio") != "aac"):
            warnings.append(f"Video codecs are {codecs}; YouTube accepts them but H.264 + AAC was expected.")
        for ext in (".srt", ".vtt"):
            p = os.path.join(folder, "video" + ext)
            if os.path.isfile(p):
                os.replace(p, os.path.join(folder, "captions" + ext))

        step(80, "Making the thumbnail")
        spec = clip.thumbnail_spec or auto_thumbnail_spec(db, clip, video, opts.get("thumbnail_style") or "bold")
        data, _mime, t_warn = thumbnail_bytes(spec, clip.id, "jpg")
        with open(os.path.join(folder, "thumbnail.jpg"), "wb") as f:
            f.write(data)
        warnings += t_warn

        step(90, "Writing title, description and tags")
        _write(os.path.join(folder, "title.txt"), title + "\n")
        _write(os.path.join(folder, "description.txt"), description + "\n")
        _write(os.path.join(folder, "tags.txt"), ", ".join(tags) + "\n")
        _write(os.path.join(folder, "hashtags.txt"), " ".join(hashtags) + "\n")
        if "[Add your links here]" in description:
            warnings.append("The description still contains the placeholder [Add your links here].")
        files = {name: os.path.getsize(os.path.join(folder, name)) for name in os.listdir(folder)
                 if not name.endswith(".part")}
        meta = {
            "generated_by": "ClipPilot AI (offline)",
            "created_at": _now(),
            "published": False,
            "note": "Not uploaded. Upload manually in YouTube Studio.",
            "preset": preset, "size": PRESETS[preset]["size"], "codec": "H.264 + AAC",
            "clip": {"id": clip.id, "start": clip.start_time, "end": clip.end_time, "duration": round(duration, 2)},
            "title": title, "description": description, "tags": tags, "hashtags": hashtags,
            "source": source_info(db, clip),
            "analysis": (state.get("generated") or {}).get("analysis"),
            "warnings": warnings,
        }
        _write(os.path.join(folder, "metadata.json"), json.dumps(meta, ensure_ascii=False, indent=2))
        files.update({"metadata.json": 0, "UPLOAD_CHECKLIST.txt": 0})
        _write(os.path.join(folder, "UPLOAD_CHECKLIST.txt"), _checklist(preset, files, duration, warnings))
        files = {name: os.path.getsize(os.path.join(folder, name)) for name in sorted(os.listdir(folder))}

        pkg.files = files
        pkg.status, pkg.progress = "completed", 100
        pkg.message = "Ready for manual upload" + (f" ({len(warnings)} note(s))" if warnings else "")
        pkg.completed_at = utcnow()
        db.commit()
    except Exception as e:
        cancelled = isinstance(e, InterruptedError) or cancel.is_set()
        if not cancelled:
            logger.exception(f"YouTube package {package_id} failed")
        db.rollback()
        pkg = db.get(YouTubePackage, package_id)
        if pkg is not None:
            pkg.status = "cancelled" if cancelled else "failed"
            pkg.message = "Cancelled by user" if cancelled else str(e)[:1000]
            pkg.completed_at = utcnow()
            db.commit()
        # A half-built folder is useless: remove only what this job created
        if folder and os.path.isdir(folder) and str(PACKAGES_DIR) in folder:
            shutil.rmtree(folder, ignore_errors=True)
            if pkg is not None:
                pkg.folder = None
                db.commit()
    finally:
        db.close()
