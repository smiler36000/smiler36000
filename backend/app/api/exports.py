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
from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import EXPORTS_DIR
from app.database import get_db, Clip, Export, Project
from app.services.brand import get_kit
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


_ASPECT_FROM_NAME = re.compile(r"_(9x16|1x1|16x9)(?:_720p)?(?:_60fps)?\.mp4$", re.IGNORECASE)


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


class ExportRequest(BaseModel):
    """Optional export options; omitted values use the saved settings."""
    aspect_ratio: Optional[AspectRatio] = None
    burn_subtitles: Optional[bool] = None
    video_quality: Optional[Quality] = None
    # Caption style options (style, position, size, uppercase,
    # highlight_keywords, words_per_line, text_color, accent_color)
    captions: Optional[dict] = None
    # Framing: auto (follow faces if found), center, follow, split (two people, 9:16)
    reframe: Optional[Literal["auto", "center", "follow", "split", "manual"]] = None
    # Pause/filler removal: {"remove_pauses": bool, "max_pause": s, "remove_fillers": bool}
    tighten: Optional[dict] = None
    normalize_audio: Optional[bool] = None
    # Format: 1080p / 720p, 30 / 60 fps (60 only for 50/60 fps sources)
    resolution: Optional[Literal["1080", "720"]] = None
    fps: Optional[Literal[30, 60]] = None
    # Brand kit id; "" = no branding for this export; omitted = default kit
    brand_kit_id: Optional[str] = None
    # Background music: {"upload": id from /api/assistant/music, "volume": 0.05-0.5}
    music: Optional[dict] = None
    # Short fade in/out at the start and end
    fades: Optional[bool] = None


def _check_brand(kit_id: Optional[str], db: Optional[Session] = None) -> None:
    owner = db.info.get("user_id") if db is not None else None
    if kit_id and get_kit(kit_id, owner) is None:
        raise HTTPException(status_code=400, detail="That brand kit doesn't exist")


def _running_export(db: Session, clip_id: int):
    return (db.query(Export)
            .filter(Export.clip_id == clip_id, Export.status.in_(["pending", "processing"]))
            .first())


def _queue_export(db: Session, clip: Clip, options: dict) -> Export:
    export = Export(
        clip_id=clip.id,
        export_path=str(EXPORTS_DIR / f"clip_{clip.id}.mp4"),
        status="pending",
        progress=0,
        message="Waiting in queue",
        options=dict(options) if options else None,
    )
    db.add(export)
    db.commit()
    db.refresh(export)
    if options:
        export_options[export.id] = dict(options)
    job_manager.submit("export", export.id)
    return export


MAX_BATCH = 50


class BatchExportRequest(ExportRequest):
    project_id: int
    # Default: every approved (or already exported) clip of the project
    clip_ids: Optional[List[int]] = None


@router.post("/batch")
def batch_export(body: BatchExportRequest, db: Session = Depends(get_db)):
    """Queue one export per approved clip, all with the same options.
    They run one after another on the background worker (8 GB RAM friendly)."""
    if not db.get(Project, body.project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    _check_brand(body.brand_kit_id, db)
    q = db.query(Clip).filter(Clip.project_id == body.project_id)
    if body.clip_ids:
        q = q.filter(Clip.id.in_(body.clip_ids), Clip.status != "rejected")
    else:
        q = q.filter(Clip.status.in_(["approved", "exported"]))
    clips = q.order_by(Clip.start_time).all()
    if not clips:
        raise HTTPException(status_code=400, detail="No approved clips to export. Approve some clips first.")
    if len(clips) > MAX_BATCH:
        raise HTTPException(status_code=400, detail=f"At most {MAX_BATCH} clips per batch")
    options = body.model_dump(exclude_none=True, exclude={"project_id", "clip_ids"})
    queued, skipped = [], []
    for clip in clips:
        if _running_export(db, clip.id):
            skipped.append({"clip_id": clip.id, "clip_title": clip.title, "reason": "Already exporting"})
            continue
        e = _queue_export(db, clip, options)
        queued.append({**export_to_dict(e), "clip_title": clip.title})
    return {"queued": queued, "skipped": skipped}


def _parse_ids(ids: str) -> List[int]:
    try:
        out = [int(x) for x in ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="ids must be comma-separated numbers")
    if len(out) > MAX_BATCH * 2:
        raise HTTPException(status_code=400, detail="Too many ids")
    return out


@router.get("/batch-status")
def batch_status(ids: str, db: Session = Depends(get_db)):
    """Status of several exports at once (ids=1,2,3)."""
    result = []
    for i in _parse_ids(ids):
        e = db.get(Export, i)
        if e is not None:
            clip = db.get(Clip, e.clip_id)
            result.append({**export_to_dict(e), "clip_title": clip.title if clip else None})
    return result


class BatchCancel(BaseModel):
    ids: List[int]


@router.post("/batch-cancel")
def batch_cancel(body: BatchCancel, db: Session = Depends(get_db)):
    """Cancel exports that are still waiting. One that is already rendering finishes."""
    cancelled = []
    for i in body.ids[: MAX_BATCH * 2]:
        e = db.get(Export, i)
        if e is not None and e.status == "pending":
            job_manager.cancel("export", e.id)
            e.status, e.message = "cancelled", "Cancelled by user"
            cancelled.append(e.id)
    db.commit()
    return {"cancelled": cancelled}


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


@router.post("/{export_id}/retry")
def retry_export(export_id: int, db: Session = Depends(get_db)):
    """Queue a failed or cancelled export again with the same options."""
    old = db.get(Export, export_id)
    if not old:
        raise HTTPException(status_code=404, detail="Export not found")
    if old.status not in ("failed", "cancelled"):
        raise HTTPException(status_code=409, detail="Only failed or cancelled exports can be retried")
    clip = db.get(Clip, old.clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if _running_export(db, clip.id):
        raise HTTPException(status_code=409, detail="Export already in progress for this clip")
    export = _queue_export(db, clip, dict(old.options or {}))
    return {**export_to_dict(export), "message": "Export queued again"}


@router.post("/{clip_id}/export")
def start_export(clip_id: int, body: Optional[ExportRequest] = None, db: Session = Depends(get_db)):
    """Queue an export of a clip (crop to aspect ratio, optional captions)."""
    clip = db.get(Clip, clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    if clip.status == "rejected":
        raise HTTPException(status_code=400, detail="Cannot export a rejected clip")

    _check_brand(body.brand_kit_id if body else None, db)
    if _running_export(db, clip_id):
        raise HTTPException(status_code=409, detail="Export already in progress for this clip")
    export = _queue_export(db, clip, body.model_dump(exclude_none=True) if body is not None else {})
    return {**export_to_dict(export), "message": "Export queued"}
