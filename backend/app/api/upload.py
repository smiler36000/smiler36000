"""Upload API router for ClipPilot AI."""

import os
import uuid
import asyncio
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks, Depends
from sqlalchemy.orm import Session
from starlette import status

from app.database import get_db, Video


router = APIRouter(prefix="/upload", tags=["upload"])


@router.post("")
async def upload_video(
    file: UploadFile = File(...),
    project_id: int = Form(None),
    db: Session = Depends(get_db),
):
    """Upload a video file."""
    # Validate file type
    allowed_types = ["video/mp4", "video/quicktime", "video/x-mkv", "video/webm"]
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type. Allowed: {', '.join(allowed_types)}",
        )

    # Validate file size (limit to 2GB for 8 GB RAM computers)
    max_size = 2 * 1024 * 1024 * 1024  # 2GB
    content = await file.read()
    if len(content) > max_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File too large. Maximum size: 2GB",
        )

    # Generate safe filename
    file_ext = os.path.splitext(file.filename)[1].lower()
    if file_ext not in [".mp4", ".mov", ".mkv", ".webm"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported video format. Use MP4, MOV, MKV, or WebM.",
        )

    safe_filename = f"{uuid.uuid4()}{file_ext}"
    storage_dir = "uploads"
    os.makedirs(storage_dir, exist_ok=True)
    storage_path = os.path.join(storage_dir, safe_filename)

    # Save file to disk (avoid loading entire video into memory)
    with open(storage_path, "wb") as f:
        f.write(content)

    # Get or create project
    project = None
    if project_id:
        project = db.query(Project).filter(Project.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
    else:
        # Create a default project
        project = Project(
            name="Untitled Project",
            storage_path=f"projects/untitled",
        )
        db.add(project)
        db.commit()
        db.refresh(project)

    # Create video record
    video = Video(
        filename=file.filename,
        original_path=storage_path,
        storage_path=storage_path,
        duration=0.0,  # Will be probed later
        file_size=len(content),
        mime_type=file.content_type,
        project_id=project.id,
        status="uploaded",
    )
    db.add(video)
    db.commit()
    db.refresh(video)

    return {
        "id": video.id,
        "filename": video.filename,
        "storage_path": video.storage_path,
        "file_size": video.file_size,
        "status": video.status,
        "project_id": project.id,
    }