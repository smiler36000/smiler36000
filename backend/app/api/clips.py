"""Clips API router for ClipPilot AI.

GET    /api/clips?project_id=N   list clips (all projects if omitted)
GET    /api/clips/{clip_id}      one clip, with its transcript text
PUT    /api/clips/{clip_id}      edit title / boundaries / status (JSON body)
DELETE /api/clips/{clip_id}
"""

import os
from typing import Optional, Literal

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import MIN_CLIP_DURATION, MAX_CLIP_DURATION
from app.database import get_db, Clip, Export, Transcript, Video
from app.services.ai.clip_detection import text_for_range, ClipDetectionService
import time

from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response

from app.config import TEMP_DIR
from app.services.captions import caption_options_for, caption_words_for, words_in_clip
from app.services.reframing import plan as plan_reframe
from app.services.video.service import ASPECT_SIZES, FFmpegError, render_clip
from app.services.video.subtitles import CAPTION_STYLES, CaptionOptions, build_ass, caption_cues, to_srt, to_vtt

PREVIEWS_DIR = TEMP_DIR / "previews"

router = APIRouter(tags=["clips"])

ClipStatus = Literal["pending", "approved", "rejected", "exported"]


def _transcript(db: Session, video_id: int) -> tuple:
    """(segments, word_timestamps) for a video; empty lists if not transcribed."""
    t = db.query(Transcript).filter(Transcript.video_id == video_id).first()
    return ((t.segments or []), (t.word_timestamps or [])) if t else ([], [])


def clip_to_dict(db: Session, c: Clip, detail: bool = False) -> dict:
    data = {
        "id": c.id,
        "project_id": c.project_id,
        "video_id": c.video_id,
        "start_time": c.start_time,
        "end_time": c.end_time,
        "duration": c.duration,
        "title": c.title,
        "score": c.score,
        "status": c.status,
        "export_path": c.export_path,
        "user_edited": bool(c.user_edited),
        "created_at": c.created_at,
        "reasons": (c.score_details or {}).get("reasons", []),
        # number of speakers in the clip, when speaker detection ran
        "speakers": ((c.score_details or {}).get("speakers") or {}).get("count"),
    }
    segments, words = _transcript(db, c.video_id)
    data["text"] = text_for_range(segments, c.start_time, c.end_time, words=words)
    from app.services.ai.categories import categorise
    data["categories"] = categorise(data["text"] or "")
    if detail and c.score_details:
        data["breakdown"] = c.score_details.get("breakdown")
        data["thumbnail_path"] = c.thumbnail_path
        data["subtitle_path"] = c.subtitle_path
    elif detail:
        data["breakdown"] = ClipDetectionService().score_clip(
            {"start": c.start_time, "end": c.end_time, "text": data["text"]}, segments
        )["breakdown"] if segments else None
        data["thumbnail_path"] = c.thumbnail_path
        data["subtitle_path"] = c.subtitle_path
    return data


@router.get("")
def list_clips(project_id: Optional[int] = None, status: Optional[str] = None, db: Session = Depends(get_db)):
    """List clips, best score first."""
    q = db.query(Clip)
    if project_id is not None:
        q = q.filter(Clip.project_id == project_id)
    if status:
        q = q.filter(Clip.status == status)
    clips = q.order_by(Clip.project_id.desc(), Clip.score.desc()).all()
    return [clip_to_dict(db, c) for c in clips]


@router.get("/{clip_id}")
def get_clip(clip_id: int, db: Session = Depends(get_db)):
    """Get a specific clip, with transcript text and score breakdown."""
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip_to_dict(db, clip, detail=True)


class ClipUpdate(BaseModel):
    title: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    status: Optional[ClipStatus] = None


@router.put("/{clip_id}")
def update_clip(clip_id: int, body: ClipUpdate, db: Session = Depends(get_db)):
    """Update a clip (title, boundaries, status). Duration is recomputed."""
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    start = clip.start_time if body.start_time is None else body.start_time
    end = clip.end_time if body.end_time is None else body.end_time
    if body.start_time is not None or body.end_time is not None:
        video = db.get(Video, clip.video_id)
        if start < 0 or end <= start:
            raise HTTPException(status_code=400, detail="end_time must be after start_time, and start_time >= 0")
        if video and video.duration and end > video.duration + 0.5:
            raise HTTPException(status_code=400, detail=f"end_time is past the end of the video ({video.duration:.1f}s)")
        if not (1 <= end - start <= MAX_CLIP_DURATION * 3):
            raise HTTPException(status_code=400, detail="Clip length must be between 1 s and 3 minutes")
        new_start, new_end = round(start, 2), round(end, 2)
        if (new_start, new_end) != (clip.start_time, clip.end_time):
            clip.user_edited = True  # re-analysis will keep this clip
        clip.start_time, clip.end_time = new_start, new_end
        clip.duration = round(end - start, 2)

    if body.title is not None:
        new_title = body.title.strip()[:255]
        if new_title != (clip.title or ""):
            clip.user_edited = True
        clip.title = new_title
    if body.status is not None:
        clip.status = body.status

    db.commit()
    db.refresh(clip)
    result = clip_to_dict(db, clip)
    if not (MIN_CLIP_DURATION <= clip.duration <= MAX_CLIP_DURATION):
        result["warning"] = f"Clip is outside the recommended {MIN_CLIP_DURATION}-{MAX_CLIP_DURATION} s range"
    return result


@router.delete("/{clip_id}")
def delete_clip(clip_id: int, db: Session = Depends(get_db)):
    """Delete a clip and its exported file(s)."""
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    files = [clip.export_path, clip.subtitle_path, clip.thumbnail_path]
    for e in db.query(Export).filter(Export.clip_id == clip_id).all():
        if e.status in ("pending", "processing"):
            raise HTTPException(status_code=409, detail="An export of this clip is still running")
        files.append(e.export_path)
        db.delete(e)
    from app.services.cleanup import package_running, remove_clip_links
    if package_running(db, [clip_id]):
        raise HTTPException(status_code=409, detail="A YouTube package is still being prepared; wait for it or cancel it first.")
    remove_clip_links(db, [clip_id])          # undo snapshots + package records of this clip
    db.flush()  # exports must be deleted before the clip (foreign key)
    db.delete(clip)
    db.commit()

    for path in set(filter(None, files)):
        if os.path.isfile(path):
            os.remove(path)

    return {"message": "Clip deleted successfully"}


# ---------------------------------------------------------------- captions

class CaptionWord(BaseModel):
    word: str
    start: float
    end: float


class CaptionWordsUpdate(BaseModel):
    words: list[CaptionWord]


def _get_clip(db: Session, clip_id: int) -> Clip:
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip


@router.get("/{clip_id}/captions")
def get_captions(clip_id: int, db: Session = Depends(get_db)):
    """The words captioned in this clip (edited version if any) and the
    caption style options that will be used."""
    clip = _get_clip(db, clip_id)
    words, _segments, edited = caption_words_for(db, clip)
    return {
        "clip_id": clip.id,
        "edited": edited,
        "words": words_in_clip(words, clip.start_time, clip.end_time),
        "options": caption_options_for(clip).to_dict(),
        "styles": {k: v["label"] for k, v in CAPTION_STYLES.items()},
    }


@router.put("/{clip_id}/captions")
def save_caption_words(clip_id: int, body: CaptionWordsUpdate, db: Session = Depends(get_db)):
    """Save corrected caption text. Timings must stay inside the clip and in
    order; empty words are dropped. Re-analysis keeps edited clips."""
    clip = _get_clip(db, clip_id)
    if len(body.words) > 5000:
        raise HTTPException(status_code=400, detail="Too many words")
    cleaned, last = [], -1.0
    for w in body.words:
        text = " ".join(w.word.split())[:60]
        if not text:
            continue
        if w.end < w.start or w.start < clip.start_time - 1 or w.end > clip.end_time + 1:
            raise HTTPException(status_code=400, detail=f"Word '{text}' has timings outside the clip")
        if w.start < last - 0.01:
            raise HTTPException(status_code=400, detail="Words must be in time order")
        last = w.start
        cleaned.append({"word": text, "start": round(w.start, 2), "end": round(w.end, 2)})
    # Keep transcript words outside the clip so a later trim doesn't lose them
    words, _s, _e = caption_words_for(db, clip)
    outside = [w for w in words or [] if w.get("end", 0) <= clip.start_time or w.get("start", 0) >= clip.end_time]
    clip.caption_words = sorted(outside + cleaned, key=lambda w: w["start"])
    clip.user_edited = True
    db.commit()
    return get_captions(clip_id, db)


@router.delete("/{clip_id}/captions")
def reset_caption_words(clip_id: int, db: Session = Depends(get_db)):
    """Discard caption edits and go back to the transcript."""
    clip = _get_clip(db, clip_id)
    clip.caption_words = None
    db.commit()
    return get_captions(clip_id, db)


@router.put("/{clip_id}/caption-settings")
def save_caption_settings(clip_id: int, options: dict, db: Session = Depends(get_db)):
    """Remember caption style options for this clip."""
    clip = _get_clip(db, clip_id)
    clip.caption_settings = CaptionOptions.from_dict({**caption_options_for(clip).to_dict(), **options}).to_dict()
    db.commit()
    return {"options": clip.caption_settings}


@router.get("/{clip_id}/captions.{fmt}")
def download_captions(clip_id: int, fmt: Literal["srt", "vtt"], db: Session = Depends(get_db)):
    """Caption file for the clip (times start at 0, like the exported video)."""
    clip = _get_clip(db, clip_id)
    words, _s, _e = caption_words_for(db, clip)
    cues = caption_cues(words, clip.start_time, clip.end_time)
    if not cues:
        raise HTTPException(status_code=404, detail="No speech in this clip to caption")
    body = to_srt(cues) if fmt == "srt" else to_vtt(cues)
    name = f"clip_{clip.id}.{fmt}"
    media = "application/x-subrip" if fmt == "srt" else "text/vtt"
    return Response(body, media_type=f"{media}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


class CaptionPreviewRequest(BaseModel):
    options: Optional[dict] = None
    aspect_ratio: Literal["9:16", "1:1", "16:9"] = "9:16"
    seconds: float = 6.0
    reframe: Optional[Literal["auto", "center", "follow", "split", "manual"]] = None


@router.post("/{clip_id}/caption-preview")
async def caption_preview(clip_id: int, body: CaptionPreviewRequest, db: Session = Depends(get_db)):
    """Render a short real preview (first few seconds of speech, low quality)
    with the given caption options. Saved in ClipPilotData/temp/previews."""
    clip = _get_clip(db, clip_id)
    video = db.get(Video, clip.video_id)
    if not video:
        raise HTTPException(status_code=404, detail="Source video missing")
    words, segments, _e = caption_words_for(db, clip)
    in_clip = words_in_clip(words, clip.start_time, clip.end_time)
    start = max(clip.start_time, (in_clip[0]["start"] - 0.3) if in_clip else clip.start_time)
    end = min(clip.end_time, start + max(2.0, min(body.seconds, 10.0)))
    options = caption_options_for(clip, body.options)
    w, h = ASPECT_SIZES[body.aspect_ratio]
    ass = build_ass(start, end, w, h, words=words, segments=segments, options=options)
    PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    out = PREVIEWS_DIR / f"clip_{clip.id}.mp4"
    t0 = time.time()
    reframe = None
    if body.reframe and body.reframe != "center":
        full, _info = await run_in_threadpool(plan_reframe, db, clip, video, body.aspect_ratio, body.reframe)
        reframe = _shift_reframe(full, start - clip.start_time, end - start)
    try:
        src = await run_in_threadpool(_resolve_or_404, db, video, clip.start_time, clip.end_time)
        await run_in_threadpool(
            render_clip, src.path, src.local(start), src.local(end), str(out),
            aspect=body.aspect_ratio, quality="low", ass_text=ass, work_dir=str(TEMP_DIR),
            reframe=reframe,
        )
    except FFmpegError as e:
        raise HTTPException(status_code=500, detail=f"Preview render failed: {e}")
    return {"url": f"/api/clips/{clip.id}/caption-preview.mp4?v={int(time.time())}",
            "render_seconds": round(time.time() - t0, 1), "options": options.to_dict(),
            "has_captions": ass is not None}


@router.get("/{clip_id}/caption-preview.mp4")
def caption_preview_file(clip_id: int, db: Session = Depends(get_db)):
    _get_clip(db, clip_id)                     # 404 unless it's the user's clip
    path = PREVIEWS_DIR / f"clip_{clip_id}.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No preview rendered yet")
    return FileResponse(path, media_type="video/mp4")


# ---------------------------------------------------------------- framing

def _shift_reframe(reframe: Optional[dict], offset: float, duration: float) -> Optional[dict]:
    """A clip-relative follow path re-based to start `offset` seconds later
    (used when previewing only part of the clip)."""
    if not reframe or reframe.get("mode") != "follow":
        return reframe
    pts = [(t - offset, x) for t, x in reframe["path"]]
    before = [p for p in pts if p[0] <= 0]
    kept = ([(0.0, before[-1][1])] if before else []) + [p for p in pts if 0 < p[0] <= duration]
    return {**reframe, "path": kept or [(0.0, reframe["path"][0][1])], "duration": duration}


@router.get("/{clip_id}/speakers")
def clip_speakers(clip_id: int, db: Session = Depends(get_db)):
    """Who speaks when inside the clip (times relative to the clip start)."""
    from app.services.ai import speakers
    from app.services.captions import transcript_for

    clip = _get_clip(db, clip_id)
    t = transcript_for(db, clip)
    detected = t is not None and t.speaker_segments is not None
    turns = speakers.turns_in(t.speaker_segments, clip.start_time, clip.end_time) if detected else []
    shares = speakers.talk_shares(t.speaker_segments, clip.start_time, clip.end_time) if detected else {}
    return {
        "available": speakers.available(),
        "detected": detected,
        "count": len(shares),
        "video_speakers": (t.speaker_info or {}).get("num_speakers") if detected else None,
        "shares": {str(k): v for k, v in shares.items()},
        "turns": [{"start": round(x["start"] - clip.start_time, 2), "end": round(x["end"] - clip.start_time, 2),
                   "speaker": x["speaker"]} for x in turns],
    }


@router.get("/{clip_id}/reframe")
async def reframe_info(clip_id: int, aspect: Literal["9:16", "1:1", "16:9"] = "9:16",
                       mode: Literal["auto", "center", "follow", "split", "manual"] = "auto",
                       db: Session = Depends(get_db)):
    """Analyse faces/scenes in the clip (cached) and show the planned framing."""
    clip = _get_clip(db, clip_id)
    video = db.get(Video, clip.video_id)
    if not video:
        raise HTTPException(status_code=404, detail="Source video missing")
    t0 = time.time()
    try:
        _reframe, info = await run_in_threadpool(plan_reframe, db, clip, video, aspect, mode)
    except RuntimeError as e:
        raise HTTPException(status_code=422, detail=str(e))
    info["analysis_seconds"] = round(time.time() - t0, 1)
    info["sheet_url"] = f"/api/clips/{clip.id}/reframe-sheet.jpg?aspect={aspect}&mode={mode}&v={int(time.time())}"
    return info


@router.get("/{clip_id}/reframe-sheet.jpg")
async def reframe_sheet(clip_id: int, aspect: Literal["9:16", "1:1", "16:9"] = "9:16",
                        mode: Literal["auto", "center", "follow", "split", "manual"] = "auto",
                        db: Session = Depends(get_db)):
    """Six frames from the clip with the planned crop drawn on them (green box)
    and detected faces (thin yellow boxes). Real frames, real plan."""
    import cv2
    import numpy as np
    from app.config import FFMPEG_EXE
    from app.services.vision import reframe as rf

    clip = _get_clip(db, clip_id)
    video = db.get(Video, clip.video_id)
    reframe, info = await run_in_threadpool(plan_reframe, db, clip, video, aspect, mode)
    analysis = rf.from_cache(clip.reframe_cache["analysis"]) if clip.reframe_cache else None
    n = 6
    times = [clip.start_time + (clip.end_time - clip.start_time) * (i + 0.5) / n for i in range(n)]
    src = await run_in_threadpool(_resolve_or_404, db, video, clip.start_time, clip.end_time)

    def grab(t):
        proc = __import__("subprocess").run(
            [str(FFMPEG_EXE), "-v", "error", "-ss", f"{src.local(t):.2f}", "-i", src.path, "-frames:v", "1",
             "-vf", "scale=480:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True, creationflags=getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0))
        return cv2.imdecode(np.frombuffer(proc.stdout, np.uint8), cv2.IMREAD_COLOR)

    def crop_rect(rel_t, w, h):
        num, den = (int(x) for x in aspect.split(":"))
        if reframe and reframe.get("mode") == "split":
            return None
        cw = min(w, h * num / den)
        ch = min(h, w * den / num)
        cx = 0.5
        if reframe and reframe.get("mode") == "follow":
            path = reframe["path"]
            cx = min(path, key=lambda p: abs(p[0] - rel_t))[1]
        x = min(max(cx * w - cw / 2, 0), w - cw)
        return int(x), int((h - ch) / 2), int(cw), int(ch)

    tiles = []
    for t in times:
        img = await run_in_threadpool(grab, t)
        if img is None:
            continue
        h, w = img.shape[:2]
        rel = t - clip.start_time
        if analysis and analysis.times:
            i = min(range(len(analysis.times)), key=lambda k: abs(analysis.times[k] - rel))
            for f in analysis.faces[i]:
                fw = f.w * w
                cv2.rectangle(img, (int(f.x * w - fw / 2), int(f.y * h - fw / 2)), (int(f.x * w + fw / 2), int(f.y * h + fw / 2)), (0, 220, 255), 1)
        r = crop_rect(rel, w, h)
        if r:
            x, y, cw, ch = r
            overlay = img.copy()
            overlay[:, :x] = overlay[:, :x] // 3
            overlay[:, x + cw:] = overlay[:, x + cw:] // 3
            img = overlay
            cv2.rectangle(img, (x, y), (x + cw - 1, y + ch - 1), (80, 220, 80), 2)
        elif reframe and reframe.get("mode") == "split":
            for (cx, _cy), col in ((reframe["left"], (80, 220, 80)), (reframe["right"], (220, 160, 60))):
                cv2.circle(img, (int(cx * w), int(h / 2)), 10, col, 3)
        cv2.putText(img, f"{rel:.1f}s", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        tiles.append(img)
    if not tiles:
        raise HTTPException(status_code=422, detail="Couldn't read frames")
    row1 = np.hstack(tiles[:3])
    row2 = np.hstack(tiles[3:6]) if len(tiles) >= 6 else None
    sheet = np.vstack([row1, row2]) if row2 is not None and row2.shape[1] == row1.shape[1] else row1
    ok, jpg = cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return Response(jpg.tobytes(), media_type="image/jpeg")


# ---------------------------------------------------------------- tightening

@router.get("/{clip_id}/tighten-preview")
def tighten_preview(clip_id: int, max_pause: float = 0.6, remove_pauses: bool = True,
                    remove_fillers: bool = False, db: Session = Depends(get_db)):
    """How much pause/filler removal would shorten the clip (nothing is rendered)."""
    from app.services.captions import transcript_for
    from app.services.video.tighten import TightenOptions, plan_cuts

    clip = _get_clip(db, clip_id)
    words, _segments, _edited = caption_words_for(db, clip)
    t = transcript_for(db, clip)
    opts = TightenOptions.from_dict({"remove_pauses": remove_pauses, "max_pause": max_pause,
                                     "remove_fillers": remove_fillers})
    _keep, stats = plan_cuts(words, clip.start_time, clip.end_time, opts,
                             envelope=(t.audio_features if t else None))
    stats["audio_checked"] = bool(t and t.audio_features)
    return stats


# ---------------------------------------------------------------- titles, descriptions, hashtags

class MetadataRequest(BaseModel):
    method: Literal["offline", "ai"] = "offline"


class MetadataUpdate(BaseModel):
    description: Optional[str] = None
    hashtags: Optional[list[str]] = None


def _video_text(db: Session, clip: Clip) -> str:
    from app.services.captions import transcript_for
    t = transcript_for(db, clip)
    return (t.text or "") if t else ""


@router.get("/{clip_id}/metadata")
def get_metadata(clip_id: int, db: Session = Depends(get_db)):
    clip = _get_clip(db, clip_id)
    from app.services.ai import llm
    return {"clip_id": clip.id, "title": clip.title, "metadata": clip.social_metadata, "ai_available": llm.available()}


@router.post("/{clip_id}/metadata")
def generate_metadata(clip_id: int, body: MetadataRequest, db: Session = Depends(get_db)):
    """Generate suggestions. Offline: instant. AI: queued on the worker
    (never at the same time as transcription); poll GET .../metadata."""
    from datetime import datetime, timezone
    from app.services.ai.metadata import generate_offline
    from app.services.ai import llm

    clip = _get_clip(db, clip_id)
    words, _s, _e = caption_words_for(db, clip)
    text = " ".join(w["word"] for w in words_in_clip(words, clip.start_time, clip.end_time))
    if not text.strip():
        raise HTTPException(status_code=400, detail="No speech in this clip")
    if body.method == "ai":
        if not llm.available():
            raise HTTPException(status_code=409, detail="The local AI model isn't installed (Settings shows how).")
        job = llm.queue_metadata_job(db, clip.id)
        return {"clip_id": clip.id, "queued": True, "job": job}
    meta = generate_offline(text, _video_text(db, clip))
    meta["generated_at"] = datetime.now(timezone.utc).isoformat()
    clip.social_metadata = meta
    db.commit()
    return get_metadata(clip_id, db)


@router.put("/{clip_id}/metadata")
def save_metadata(clip_id: int, body: MetadataUpdate, db: Session = Depends(get_db)):
    """Save the user's edited description / hashtags."""
    clip = _get_clip(db, clip_id)
    meta = dict(clip.social_metadata or {})
    if body.description is not None:
        meta["description"] = body.description.strip()[:2000]
    if body.hashtags is not None:
        tags = []
        for t in body.hashtags:
            t = "#" + "".join(ch for ch in t if ch.isalnum() or ch == "_")
            if len(t) > 1 and t.lower() not in (x.lower() for x in tags):
                tags.append(t[:40])
        meta["hashtags"] = tags[:15]
    meta["edited"] = True
    clip.social_metadata = meta
    db.commit()
    return get_metadata(clip_id, db)


def _resolve_or_404(db, video, start, end):
    from app.services.media_source import MediaUnavailable, resolve
    try:
        return resolve(db, video, start, end)
    except MediaUnavailable as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.get("/{clip_id}/source")
async def clip_source(clip_id: int, db: Session = Depends(get_db)):
    """Playable media for the editor/preview: a URL plus the source time of
    the file's zero (``offset``) and the range it covers.  For audio-first
    videos the clip's section is fetched first if it isn't stored yet."""
    from app.services.media_source import SEGMENT_PAD, covering, is_audio_first

    clip = _get_clip(db, clip_id)
    video = db.get(Video, clip.video_id)
    if not video:
        raise HTTPException(status_code=404, detail="Source video missing")
    if not is_audio_first(video):
        return {"mode": "full", "url": f"/api/media/videos/{video.id}", "offset": 0.0,
                "start": 0.0, "end": video.duration}
    # Room to trim: cover the clip plus padding when possible
    a = max(0.0, clip.start_time - SEGMENT_PAD / 2)
    b = min(video.duration or clip.end_time, clip.end_time + SEGMENT_PAD / 2)
    # Fetches more when the clip was trimmed up to its section's edge
    await run_in_threadpool(_resolve_or_404, db, video, a, b)
    seg = covering(db, video, a, b) or covering(db, video, clip.start_time, clip.end_time)
    if seg is None:
        raise HTTPException(status_code=409, detail="This clip's part of the video isn't available yet.")
    return {"mode": "audio_first", "url": f"/api/media/sections/{seg.id}", "offset": seg.offset,
            "start": seg.start, "end": seg.end}
