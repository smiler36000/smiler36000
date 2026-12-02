"""Projects API router."""

import logging
import os

from fastapi import APIRouter, Form, HTTPException, Depends
from sqlalchemy.orm import Session

from app.database import get_db, Project, Video, Clip, Export, Transcript, ProcessingJob

logger = logging.getLogger(__name__)

router = APIRouter(tags=["projects"])

ACTIVE_JOB_STATES = ["pending", "transcribing", "analysing"]


def unique_project_name(db: Session, base: str) -> str:
    """Return `base`, or `base (2)`, `base (3)`... if the name is taken."""
    base = (base or "Untitled Project").strip()[:200] or "Untitled Project"
    name, n = base, 2
    while db.query(Project.id).filter(Project.name == name).first():
        name = f"{base} ({n})"
        n += 1
    return name


def project_to_dict(db: Session, p: Project, include_videos: bool = False) -> dict:
    data = {
        "id": p.id,
        "name": p.name,
        "description": p.description,
        "status": p.status,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
        "video_count": p.video_count,
        "clip_count": p.clip_count,
        "total_duration": p.total_duration,
    }
    latest_job = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.project_id == p.id)
        .order_by(ProcessingJob.id.desc())
        .first()
    )
    data["latest_job"] = (
        {
            "job_id": latest_job.id,
            "status": latest_job.status,
            "progress": latest_job.progress,
            "message": latest_job.message,
        }
        if latest_job
        else None
    )
    if include_videos:
        videos = db.query(Video).filter(Video.project_id == p.id).order_by(Video.id).all()
        data["videos"] = [
            {
                "id": v.id,
                "filename": v.filename,
                "duration": v.duration,
                "file_size": v.file_size,
                "mime_type": v.mime_type,
            }
            for v in videos
        ]
        # Convenience for the single-video UI
        data["video"] = data["videos"][0] if data["videos"] else None
    return data


@router.post("")
def create_project(
    name: str = Form(...),
    description: str = Form(None),
    db: Session = Depends(get_db),
):
    """Create a new project."""
    if db.query(Project.id).filter(Project.name == name.strip()).first():
        raise HTTPException(status_code=409, detail=f"A project named '{name}' already exists")
    project = Project(
        name=name.strip(),
        description=description,
        status="pending",
        storage_path="",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project_to_dict(db, project)


@router.get("")
def list_projects(db: Session = Depends(get_db)):
    """List all projects, newest first."""
    projects = db.query(Project).order_by(Project.id.desc()).all()
    return [project_to_dict(db, p) for p in projects]


@router.get("/{project_id}")
def get_project(project_id: int, db: Session = Depends(get_db)):
    """Get a project, including its videos and latest processing job."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project_to_dict(db, project, include_videos=True)


@router.delete("/{project_id}")
def delete_project(project_id: int, db: Session = Depends(get_db)):
    """Delete a project with its videos, transcripts, clips and exports.

    Uploaded source videos and exported clip files are removed from disk.
    """
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    busy = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.project_id == project_id, ProcessingJob.status.in_(ACTIVE_JOB_STATES))
        .first()
    )
    if busy:
        raise HTTPException(status_code=409, detail="Project is being processed. Cancel the job first.")

    files_to_remove = []
    clips = db.query(Clip).filter(Clip.project_id == project_id).all()
    clip_ids = [c.id for c in clips]
    if clip_ids:
        for e in db.query(Export).filter(Export.clip_id.in_(clip_ids)).all():
            if e.status in ("pending", "processing"):
                raise HTTPException(status_code=409, detail="An export for this project is still running")
            files_to_remove.append(e.export_path)
            db.delete(e)
    db.flush()  # exports before clips
    for c in clips:
        files_to_remove += [c.export_path, c.thumbnail_path, c.subtitle_path]
        db.delete(c)
    db.query(Transcript).filter(Transcript.project_id == project_id).delete()
    db.query(ProcessingJob).filter(ProcessingJob.project_id == project_id).delete()
    db.flush()  # clips/exports must be gone before their videos
    for v in db.query(Video).filter(Video.project_id == project_id).all():
        files_to_remove.append(v.storage_path)
        db.delete(v)
    db.flush()  # no ORM relationships are declared, so order deletes explicitly
    db.delete(project)
    db.commit()

    for path in set(filter(None, files_to_remove)):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError as e:
            logger.warning(f"Could not delete {path}: {e}")

    return {"message": "Project deleted successfully"}
