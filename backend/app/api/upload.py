"""Owner-file upload API for ClipPilot AI.

ClipPilot is YouTube-only.  Automatic retrieval from YouTube is not
available because no official API returns the media file.  The authorised
content path is the owner's own download from YouTube Studio or Google
Takeout: the user chooses that local file, confirms they have the right to
use it, and passes the validated YouTube link as ``source_url`` (reference
only).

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
from app.api.projects import unique_project_name, apply_source
from app.services.sources.youtube import YouTubeLinkError, parse_youtube_url
from app.services.video.service import probe_video, FFmpegError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["upload"])

CHUNK_SIZE = 1024 * 1024  # 1 MB


@router.post("")
async def upload_video(
    file: UploadFile = File(...),
    project_id: int = Form(None),
    source_url: str = Form(None),
    source_title: str = Form(None),
    owner_confirmed: bool = Form(False),
    db: Session = Depends(get_db),
):
    """Upload a local video file (MP4, MOV, MKV, WebM; up to 2 GB).

    This is the owner-authorized YouTube path: the user downloads their own
    video through YouTube Studio or Google Takeout and chooses it here.
    ``source_url`` (a YouTube link) and ``source_title`` are saved on the
    project as reference information only; nothing is downloaded from
    YouTube.  When a source link is supplied, ``owner_confirmed`` must be
    true: the user attests that they downloaded the file themselves and may
    use it.
    """
    source = None
    if source_url:
        try:  # validate before receiving the (possibly large) file
            source = parse_youtube_url(source_url)
        except YouTubeLinkError as e:
            raise HTTPException(status_code=400, detail=f"Source link: {e}")
        if not owner_confirmed:
            raise HTTPException(
                status_code=400,
                detail="Confirm that you downloaded this file yourself from YouTube Studio "
                       "or Google Takeout and have the right to use it.",
            )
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
    name = uuid.uuid4().hex
    storage_path = str(UPLOADS_DIR / f"{name}{file_ext}")
    # Received as "<id>.part<ext>" and renamed only after FFprobe accepts it,
    # so an interrupted upload never looks like a finished video.
    part_path = str(UPLOADS_DIR / f"{name}.part{file_ext}")

    # Stream to disk in chunks, enforcing the size limit as we go
    size = 0
    try:
        with open(part_path, "wb") as out:
            while chunk := await file.read(CHUNK_SIZE):
                size += len(chunk)
                if size > MAX_VIDEO_SIZE:
                    raise HTTPException(status_code=413, detail="File too large. Maximum size: 2 GB")
                await run_in_threadpool(out.write, chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="The uploaded file is empty")

        # Verify it is a real, readable video
        try:
            info = await run_in_threadpool(probe_video, part_path)
        except FFmpegError as e:
            raise HTTPException(status_code=400, detail=f"Not a readable video file: {e}")
        if not info.get("width"):
            raise HTTPException(status_code=400, detail="The file has no video stream")
        os.replace(part_path, storage_path)
    except BaseException:
        if os.path.exists(part_path):
            os.remove(part_path)
        raise
    finally:
        await file.close()

    if project is None:
        stem = os.path.splitext(original_name)[0]
        base_name = (source_title or "").strip() or stem
        project = Project(name=unique_project_name(db, base_name), status="pending", storage_path="")
        db.add(project)
        db.flush()

    if source is not None:
        apply_source(project, source, source_title)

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
        "source_url": project.source_url,
    }
