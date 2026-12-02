"""Exports API router for ClipPilot AI.

POST /api/exports/{clip_id}/export   queue an export of a clip
GET  /api/exports/{clip_id}          latest export of a clip
GET  /api/exports/{export_id}/status status of one export job

Phase 1 exports are stream-copy cuts of the source video into
ClipPilotData/exports (no reframing or subtitles yet; the start snaps to
the nearest keyframe).
"""

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session

from app.config import EXPORTS_DIR
from app.database import get_db, Clip, Export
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


@router.post("/{clip_id}/export")
def start_export(clip_id: int, db: Session = Depends(get_db)):
    """Queue an export of a clip."""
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

    job_manager.submit("export", export.id)
    return {**export_to_dict(export), "message": "Export queued"}
