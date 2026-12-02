"""Exports API router for ClipPilot AI."""

import os
from fastapi import APIRouter, HTTPException, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.database import get_db, Clip, Export
from app.services.video.service import export_clip as do_export


router = APIRouter(prefix="/exports", tags=["exports"])


@router.get("/{clip_id}")
async def get_export(
    clip_id: int,
    db: Session = Depends(get_db),
):
    """Get export status for a clip."""
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    # Find associated export
    export = db.query(Export).filter(Export.clip_id == clip_id).first()
    if not export:
        return {
            "clip_id": clip_id,
            "export_status": "not_started",
            "export_path": None,
        }

    return {
        "clip_id": clip_id,
        "export_status": export.status,
        "progress": export.progress,
        "export_path": export.export_path,
        "message": export.message,
    }


@router.post("/{clip_id}/export")
async def start_export(
    clip_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Start exporting a clip."""
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")

    if clip.status == "rejected":
        raise HTTPException(
            status_code=400,
            detail="Cannot export a rejected clip",
        )

    # Check if export already in progress
    existing_export = db.query(Export).filter(Export.clip_id == clip_id).first()
    if existing_export and existing_export.status in ["processing", "pending"]:
        raise HTTPException(
            status_code=400,
            detail="Export already in progress for this clip",
        )

    # Create export record
    export = Export(
        clip_id=clip_id,
        status="pending",
        progress=0,
    )
    db.add(export)
    db.commit()
    db.refresh(export)

    # Start background export task
    background_tasks.add_task(
        run_export_task,
        export_id=export.id,
        clip=clip,
        db_session_factory=lambda: db,
    )

    return {
        "export_id": export.id,
        "status": export.status,
        "message": "Export started in background",
    }


async def run_export_task(
    export_id: int,
    clip: Clip,
    db_session_factory,
):
    """Run the export task in the background."""
    from sqlalchemy.orm import Session

    db = db_session_factory()

    try:
        export = db.query(Export).filter(Export.id == export_id).first()
        if not export:
            return

        export.status = "processing"
        export.progress = 10
        db.commit()

        # Export the clip using the video processor
        from app.services.video.service import export_clip as do_export

        result = await do_export(
            clip_start=clip.start_time,
            clip_end=clip.end_time,
            input_video=clip.video_id,
            output_path=f"exports/clip_{clip.id}.mp4",
        )

        export.status = "completed" if result else "failed"
        export.progress = 100
        export.message = result or "Export failed"
        export.completed_at = db.func.now()

        # Update clip export path
        clip.export_path = result
        db.commit()

    except Exception as e:
        logging.error(f"Export task error: {e}")
        export = db.query(Export).filter(Export.id == export_id).first()
        if export:
            export.status = "failed"
            export.message = str(e)
            db.commit()
    finally:
        db.close()