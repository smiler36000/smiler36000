"""Exports API router for ClipPilot AI.

POST /api/exports/{clip_id}/export   queue an export of a clip
GET  /api/exports/{clip_id}          latest export of a clip
GET  /api/exports/{export_id}/status status of one export job

GET  /api/exports/{export_id}/download  the MP4 file
GET  /api/exports?clip_id=N          every finished export file (all formats)

Exports are frame-accurate renders into ClipPilotData/exports: centre
crop to 9:16 / 1:1 / 16:9, optional word-timed captions, H.264 + AAC.
"""

import os
import re
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import EXPORTS_DIR
from app.database import get_db, Clip, Export
from app.services.pipeline import export_options
from app.settings_store import AspectRatio, Quality
from app.utils.job_manager import job_manager

router = APIRouter(tags=["exports"])


def export_to_dict(e: Export) -> dict:
    return {
        "export_id": e.id,
        "clip_id": e.clip_id,
        "status": e.status,
        "progress": e.progress,
        "export_path": e.export_path if e.status == "completed" else None,
        "message": e.message,
        "created_at": e.created_at,
        "completed_at": e.completed_at,
    }


_ASPECT_FROM_NAME = re.compile(r"_(9x16|1x1|16x9)\.mp4$", re.IGNORECASE)


@router.get("")
def list_exports(clip_id: Optional[int] = None, db: Session = Depends(get_db)):
    """Every finished export file, newest first (optionally for one clip).

    Exporting the same clip in the same format again overwrites that file,
    so only the newest record per file path is returned."""
    q = db.query(Export).filter(Export.status == "completed")
    if clip_id is not None:
        q = q.filter(Export.clip_id == clip_id)
    seen, result = set(), []
    for e in q.order_by(Export.id.desc()).all():
        key = os.path.normcase(e.export_path)
        if key in seen:
            continue
        seen.add(key)
        m = _ASPECT_FROM_NAME.search(e.export_path)
        clip = db.get(Clip, e.clip_id)
        result.append({
            **export_to_dict(e),
            "aspect_ratio": m.group(1).replace("x", ":") if m else None,
            "file_name": os.path.basename(e.export_path),
            "file_exists": os.path.isfile(e.export_path),
            "file_size": os.path.getsize(e.export_path) if os.path.isfile(e.export_path) else None,
            "clip_title": clip.title if clip else None,
            "project_id": clip.project_id if clip else None,
        })
    return result


@router.get("/{clip_id}")
def get_export(clip_id: int, db: Session = Depends(get_db)):
    """Latest export status for a clip."""
    if not db.get(Clip, clip_id):
        raise HTTPException(status_code=404, detail="Clip not found")
    export = db.query(Export).filter(Export.clip_id == clip_id).order_by(Export.id.desc()).first()
    if not export:
        return {"clip_id": clip_id, "status": "not_started", "export_path": None}
    return export_to_dict(export)


@router.get("/{export_id}/status")
def get_export_status(export_id: int, db: Session = Depends(get_db)):
    """Status of a specific export job."""
    export = db.get(Export, export_id)
    if not export:
        raise HTTPException(status_code=404, detail="Export not found")
    return export_to_dict(export)


class ExportRequest(BaseModel):
    """Optional export options; omitted values use the saved settings."""
    aspect_ratio: Optional[AspectRatio] = None
    burn_subtitles: Optional[bool] = None
    video_quality: Optional[Quality] = None
    # Caption style options (style, position, size, uppercase,
    # highlight_keywords, words_per_line, text_color, accent_color)
    captions: Optional[dict] = None
    # Framing: auto (follow faces if found), center, follow, split (two people, 9:16)
    reframe: Optional[Literal["auto", "center", "follow", "split"]] = None
    # Pause/filler removal: {"remove_pauses": bool, "max_pause": s, "remove_fillers": bool}
    tighten: Optional[dict] = None
    normalize_audio: Optional[bool] = None


@router.get("/{export_id}/download")
def download_export(export_id: int, db: Session = Depends(get_db)):
    """Download a finished export as an MP4 file."""
    export = db.get(Export, export_id)
    if not export or export.status != "completed":
        raise HTTPException(status_code=404, detail="Export not found or not finished")
    if not os.path.isfile(export.export_path):
        raise HTTPException(status_code=410, detail="The exported file was moved or deleted")
    return FileResponse(export.export_path, media_type="video/mp4",
                        filename=os.path.basename(export.export_path))


@router.post("/{clip_id}/export")
def start_export(clip_id: int, body: Optional[ExportRequest] = None, db: Session = Depends(get_db)):
    """Queue an export of a clip (crop to aspect ratio, optional captions)."""
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if clip.status == "rejected":
        raise HTTPException(status_code=400, detail="Cannot export a rejected clip")

    running = (
        db.query(Export)
        .filter(Export.clip_id == clip_id, Export.status.in_(["pending", "processing"]))
        .first()
    )
    if running:
        raise HTTPException(status_code=409, detail="Export already in progress for this clip")

    export = Export(
        clip_id=clip_id,
        export_path=str(EXPORTS_DIR / f"clip_{clip_id}.mp4"),
        status="pending",
        progress=0,
        message="Waiting in queue",
    )
    db.add(export)
    db.commit()
    db.refresh(export)

    if body is not None:
        export_options[export.id] = body.model_dump(exclude_none=True)
    job_manager.submit("export", export.id)
    return {**export_to_dict(export), "message": "Export queued"}
