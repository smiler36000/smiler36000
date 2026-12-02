"""Media API router: stream uploaded videos to the browser for preview.

FileResponse supports HTTP Range requests, so the <video> element can
seek without downloading the whole file.
"""

import os

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db, Video

router = APIRouter(tags=["media"])

MIME = {".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".webm": "video/webm"}


@router.get("/videos/{video_id}")
def stream_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if not video or not os.path.isfile(video.storage_path):
        raise HTTPException(status_code=404, detail="Video not found")
    ext = os.path.splitext(video.storage_path)[1].lower()
    return FileResponse(video.storage_path, media_type=MIME.get(ext, "application/octet-stream"))
