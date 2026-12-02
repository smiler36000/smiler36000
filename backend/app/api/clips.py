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
