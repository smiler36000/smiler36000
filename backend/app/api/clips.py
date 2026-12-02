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
    }
    segments, words = _transcript(db, c.video_id)
    data["text"] = text_for_range(segments, c.start_time, c.end_time, words=words)
    if detail:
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


@router.post("/{clip_id}/caption-preview")
async def caption_preview(clip_id: int, body: CaptionPreviewRequest, db: Session = Depends(get_db)):
    """Render a short real preview (first few seconds of speech, low quality)
    with the given caption options. Saved in ClipPilotData/temp/previews."""
    clip = _get_clip(db, clip_id)
    video = db.get(Video, clip.video_id)
    if not video or not os.path.isfile(video.storage_path):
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
    try:
        await run_in_threadpool(
            render_clip, video.storage_path, start, end, str(out),
            aspect=body.aspect_ratio, quality="low", ass_text=ass, work_dir=str(TEMP_DIR),
        )
    except FFmpegError as e:
        raise HTTPException(status_code=500, detail=f"Preview render failed: {e}")
    return {"url": f"/api/clips/{clip.id}/caption-preview.mp4?v={int(time.time())}",
            "render_seconds": round(time.time() - t0, 1), "options": options.to_dict(),
            "has_captions": ass is not None}


@router.get("/{clip_id}/caption-preview.mp4")
def caption_preview_file(clip_id: int):
    path = PREVIEWS_DIR / f"clip_{clip_id}.mp4"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No preview rendered yet")
    return FileResponse(path, media_type="video/mp4")
