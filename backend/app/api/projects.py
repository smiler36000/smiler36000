"""Projects API router."""

import os

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends
from sqlalchemy.orm import Session
from starlette import status

from app.database import get_db, Project, Video

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("")
async def create_project(
    name: str = Form(...),
    description: str = Form(None),
    db: Session = Depends(get_db),
):
    """Create a new project."""
    project = Project(
        name=name,
        description=description,
        status="pending",
        storage_path=f"projects/{name}",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return {"id": project.id, "name": project.name, "status": project.status}


@router.get("")
async def list_projects(db: Session = Depends(get_db)):
    """List all projects."""
    projects = db.query(Project).all()
    return [
        {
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
        for p in projects
    ]


@router.get("/{project_id}")
async def get_project(
    project_id: int,
    db: Session = Depends(get_db),
):
    """Get a specific project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return {
        "id": project.id,
        "name": project.name,
        "description": project.description,
        "status": project.status,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
        "video_count": project.video_count,
        "clip_count": project.clip_count,
        "total_duration": project.total_duration,
    }


@router.delete("/{project_id}")
async def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
):
    """Delete a project and associated data."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    # Delete associated videos and files
    videos = db.query(Video).filter(Video.project_id == project_id).all()
    for video in videos:
        # Remove file from storage
        if os.path.exists(video.original_path):
            os.remove(video.original_path)
        if os.path.exists(video.storage_path):
            os.remove(video.storage_path)
        db.delete(video)

    db.delete(project)
    db.commit()

    return {"message": "Project deleted successfully"}