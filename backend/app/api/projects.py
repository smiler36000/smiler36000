"""Projects API router."""

import logging
import os
from typing import Optional

from fastapi import APIRouter, Form, HTTPException, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import THUMBNAILS_DIR
from app.services.sources.youtube import YouTubeLinkError, fetch_oembed, parse_youtube_url

from app.database import get_db, Project, Video, Clip, Export, Transcript, ProcessingJob

logger = logging.getLogger(__name__)

router = APIRouter(tags=["projects"])

ACTIVE_JOB_STATES = ["pending", "transcribing", "analysing"]


def unique_project_name(db: Session, base: str, owner_id: Optional[int] = None) -> str:
    """Return `base`, or `base (2)`, `base (3)`... if the owner already has
    a project with that name (names are unique per account). A request's
    session is already limited to its user; background jobs pass owner_id."""
    base = (base or "Untitled Project").strip()[:200] or "Untitled Project"
    name, n = base, 2
    q = db.query(Project.id)
    if owner_id is not None:
        q = q.filter(Project.owner_id == owner_id)
    while q.filter(Project.name == name).first():
        name = f"{base} ({n})"
        n += 1
    return name


def apply_source(project: Project, source: dict, title: Optional[str] = None) -> None:
    """Store a parsed YouTube link on a project (reference only)."""
    project.source_type = "youtube"
    project.source_url = source["canonical_url"]
    project.source_video_id = source["video_id"]
    project.source_title = (title or "").strip()[:300] or None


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
        "source": (
            {
                "type": p.source_type,
                "url": p.source_url,
                "video_id": p.source_video_id,
                "title": p.source_title,
            }
            if p.source_url
            else None
        ),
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
    first = db.query(Video.id).filter(Video.project_id == p.id).order_by(Video.id).first()
    data["cover_video_id"] = first[0] if first else None    # for project thumbnails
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


class ProjectUpdate(BaseModel):
    """Fields that can be changed. `source_url: null` removes the source link."""
    name: Optional[str] = None
    source_url: Optional[str] = None
    source_title: Optional[str] = None
    lookup_title: bool = True


@router.patch("/{project_id}")
async def update_project(project_id: int, body: ProjectUpdate, db: Session = Depends(get_db)):
    """Rename a project or add/change/remove its YouTube source link."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    fields = body.model_fields_set

    if "name" in fields and body.name is not None:
        new_name = body.name.strip()[:200]
        if not new_name:
            raise HTTPException(status_code=400, detail="Project name can't be empty")
        clash = db.query(Project.id).filter(Project.name == new_name, Project.id != project_id).first()
        if clash:
            raise HTTPException(status_code=409, detail=f"A project named '{new_name}' already exists")
        project.name = new_name

    if "source_url" in fields:
        if not body.source_url:
            project.source_type = project.source_url = project.source_video_id = project.source_title = None
        else:
            try:
                source = parse_youtube_url(body.source_url)
            except YouTubeLinkError as e:
                raise HTTPException(status_code=400, detail=str(e))
            title = body.source_title
            if not title and body.lookup_title:
                meta = await run_in_threadpool(fetch_oembed, source["video_id"])
                title = meta.get("title")
            apply_source(project, source, title)
    elif "source_title" in fields and project.source_url:
        project.source_title = (body.source_title or "").strip()[:300] or None

    db.commit()
    db.refresh(project)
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
    from app.services.cleanup import package_running, remove_clip_links, remove_project_sessions
    if package_running(db, clip_ids):
        raise HTTPException(status_code=409, detail="A YouTube package is still being prepared; wait for it or cancel it first.")
    remove_clip_links(db, clip_ids)       # undo snapshots + package records (folders on disk are kept)
    remove_project_sessions(db, project_id)
    db.flush()  # exports before clips
    for c in clips:
        files_to_remove += [c.export_path, c.thumbnail_path, c.subtitle_path]
        db.delete(c)
    db.query(Transcript).filter(Transcript.project_id == project_id).delete()
    db.query(ProcessingJob).filter(ProcessingJob.project_id == project_id).delete()
    db.flush()  # clips/exports must be gone before their videos
    from app.database import VideoSegment
    from app.services.media_source import stored_files, video_dir
    dirs_to_remove = []
    for v in db.query(Video).filter(Video.project_id == project_id).all():
        files_to_remove += stored_files(db, v)          # source file + clip sections
        db.query(VideoSegment).filter(VideoSegment.video_id == v.id).delete()
        dirs_to_remove.append(video_dir(v.id))
        files_to_remove.append(str(THUMBNAILS_DIR / f"video_{v.id}.jpg"))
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
    for d in dirs_to_remove:
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass

    return {"message": "Project deleted successfully"}
