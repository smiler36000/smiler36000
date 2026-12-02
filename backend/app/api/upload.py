"""Upload API router for ClipPilot AI.

The upload is copied to UPLOADS_DIR in 1 MB chunks, so memory use stays
flat regardless of file size. (Starlette spools the incoming request to
TEMP_DIR on D: while it is being received.) After saving, FFprobe checks
that the file really is a readable video and records its duration.
"""

import logging
import os
import uuid

from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.config import UPLOADS_DIR, MAX_VIDEO_SIZE, SUPPORTED_VIDEO_EXTENSIONS
from app.database import get_db, Project, Video
from app.api.projects import unique_project_name
from app.services.video.service import probe_video, FFmpegError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["upload"])

CHUNK_SIZE = 1024 * 1024  # 1 MB


@router.post("")
async def upload_video(
    file: UploadFile = File(...),
    project_id: int = Form(None),
    db: Session = Depends(get_db),
):
    """Upload a video file (MP4, MOV, MKV, WebM; up to 2 GB)."""
    original_name = os.path.basename(file.filename or "video")
    file_ext = os.path.splitext(original_name)[1].lower()
    if file_ext not in SUPPORTED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported video format. Use MP4, MOV, MKV, or WebM.",
        )

    project = None
    if project_id:
        project = db.get(Project, project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    storage_path = str(UPLOADS_DIR / f"{uuid.uuid4().hex}{file_ext}")

    # Stream to disk in chunks, enforcing the size limit as we go
    size = 0
    try:
        with open(storage_path, "wb") as out:
            while chunk := await file.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_VIDEO_SIZE:
                    raise HTTPException(status_code=413, detail="File too large. Maximum size: 2 GB")
                await run_in_threadpool(out.write, chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="The uploaded file is empty")

        # Verify it is a real, readable video
        try:
            info = await run_in_threadpool(probe_video, storage_path)
        except FFmpegError as e:
            raise HTTPException(status_code=400, detail=f"Not a readable video file: {e}")
        if not info.get("width"):
            raise HTTPException(status_code=400, detail="The file has no video stream")
    except BaseException:
        if os.path.exists(storage_path):
            os.remove(storage_path)
        raise
    finally:
        await file.close()

    if project is None:
        stem = os.path.splitext(original_name)[0]
        project = Project(name=unique_project_name(db, stem), status="pending", storage_path="")
        db.add(project)
        db.flush()

    video = Video(
        project_id=project.id,
        filename=original_name,
        original_path=original_name,
        storage_path=storage_path,
        duration=info.get("duration") or 0.0,
        file_size=size,
        mime_type=file.content_type,
    )
    db.add(video)
    project.video_count = (project.video_count or 0) + 1
    project.total_duration = (project.total_duration or 0.0) + video.duration
    project.status = "uploaded"
    db.commit()
    db.refresh(video)

    logger.info(f"Uploaded {original_name} ({size} bytes) -> {storage_path}")
    return {
        "id": video.id,
        "filename": video.filename,
        "file_size": video.file_size,
        "duration": video.duration,
        "width": info.get("width"),
        "height": info.get("height"),
        "has_audio": info.get("has_audio"),
        "project_id": project.id,
        "project_name": project.name,
    }
