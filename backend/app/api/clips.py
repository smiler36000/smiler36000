"""Clips API router for ClipPilot AI."""

import os

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session

from app.database import get_db, Project, Video, Clip, Export


router = APIRouter(prefix="/clips", tags=["clips"])


@router.get("/{project_id}")
async def get_clips(
    project_id: int,
    db: Session = Depends(get_db),
):
    """Get all clips for a project."""
    clips = db.query(Clip).filter(Clip.project_id == project_id).all()
    return [
        {
            "id": c.id,
            "start_time": c.start_time,
            "end_time": c.end_time,
            "duration": c.duration,
            "title": c.title,
            "score": c.score,
            "status": c.status,
            "created_at": c.created_at,
        }
        for c in clips
    ]


@router.get("/{clip_id}")
async def get_clip(
    clip_id: int,
    db: Session = Depends(get_db),
):
    """Get a specific clip."""
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(
            status_code=404,
            detail="Clip not found",
        )
    return {
        "id": clip.id,
        "project_id": clip.project_id,
        "video_id": clip.video_id,
        "start_time": clip.start_time,
        "end_time": clip.end_time,
        "duration": clip.duration,
        "title": clip.title,
        "score": clip.score,
        "status": clip.status,
        "thumbnail_path": clip.thumbnail_path,
        "subtitle_path": clip.subtitle_path,
        "export_path": clip.export_path,
        "created_at": clip.created_at,
        "updated_at": clip.updated_at,
    }


@router.put("/{clip_id}")
async def update_clip(
    clip_id: int,
    title: str = None,
    start_time: float = None,
    end_time: float = None,
    status: str = None,
    db: Session = Depends(get_db),
):
    """Update a clip (edit boundaries, title, status)."""
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(
            status_code=404,
            detail="Clip not found",
        )

    if title is not None:
        clip.title = title
    if start_time is not None:
        clip.start_time = start_time
    if end_time is not None:
        clip.end_time = end_time
    if status is not None:
        clip.status = status

    clip.updated_at = db.func.now()
    db.commit()
    db.refresh(clip)

    return {
        "id": clip.id,
        "start_time": clip.start_time,
        "end_time": clip.end_time,
        "duration": clip.duration,
        "title": clip.title,
        "score": clip.score,
        "status": clip.status,
    }


@router.delete("/{clip_id}")
async def delete_clip(
    clip_id: int,
    db: Session = Depends(get_db),
):
    """Delete a clip."""
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(
            status_code=404,
            detail="Clip not found",
        )

    # Clean up export if exists
    if clip.export_path and os.path.exists(clip.export_path):
        os.remove(clip.export_path)

    # Clean up subtitle if exists
    if clip.subtitle_path and os.path.exists(clip.subtitle_path):
        os.remove(clip.subtitle_path)

    # Clean up thumbnail if exists
    if clip.thumbnail_path and os.path.exists(clip.thumbnail_path):
        os.remove(clip.thumbnail_path)

    db.delete(clip)
    db.commit()

    return {"message": "Clip deleted successfully"}