"""Media API router: stream uploaded videos to the browser for preview.

FileResponse supports HTTP Range requests, so the <video> element can
seek without downloading the whole file.
"""

import os

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from fastapi.concurrency import run_in_threadpool

from app.config import THUMBNAILS_DIR, TEMP_DIR
from app.database import get_db, Clip, Video
from app.services.video.service import FFmpegError, run_ffmpeg

router = APIRouter(tags=["media"])

MIME = {".m4a": "audio/mp4", ".opus": "audio/ogg", ".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".webm": "video/webm"}


@router.get("/videos/{video_id}")
def stream_video(video_id: int, db: Session = Depends(get_db)):
    video = db.get(Video, video_id)
    if not video or not os.path.isfile(video.storage_path):
        raise HTTPException(status_code=404, detail="Video not found")
    ext = os.path.splitext(video.storage_path)[1].lower()
    return FileResponse(video.storage_path, media_type=MIME.get(ext, "application/octet-stream"))


def thumbnail_path(video_id: int):
    return THUMBNAILS_DIR / f"video_{video_id}.jpg"


def _make_thumbnail(src: str, duration: float, dst) -> None:
    """One frame (about 10% in, at most 30 s), 640 px wide JPEG. Written to
    temp first and then moved, so a half-written image is never served."""
    import uuid
    t = max(0.0, min((duration or 0) * 0.1, 30.0))
    tmp = TEMP_DIR / f"thumb_{uuid.uuid4().hex}.jpg"
    try:
        run_ffmpeg(["-ss", f"{t:.2f}", "-i", src, "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(tmp)], timeout=60)
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink()


@router.get("/sections/{segment_id}")
def stream_section(segment_id: int, db: Session = Depends(get_db)):
    """A fetched clip section of an audio-first video (MP4, starts at zero)."""
    from app.database import VideoSegment
    seg = db.get(VideoSegment, segment_id)
    if not seg or not os.path.isfile(seg.path):
        raise HTTPException(status_code=404, detail="Section not found")
    return FileResponse(seg.path, media_type="video/mp4")


@router.get("/videos/{video_id}/thumbnail.jpg")
async def video_thumbnail(video_id: int, db: Session = Depends(get_db)):
    """Still image of a video (preview fallback). Cached in ClipPilotData/thumbnails.
    Audio-first videos use a stored clip section (nothing is fetched for this)."""
    from app.services.media_source import any_frame_source
    video = db.get(Video, video_id)
    src = any_frame_source(db, video) if video else None
    if src is None:
        raise HTTPException(status_code=404, detail="Video not found")
    dst = thumbnail_path(video_id)
    if not dst.is_file():
        THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
        try:
            await run_in_threadpool(_make_thumbnail, src.path, (src.end - src.offset) if src.mode != "full" else video.duration, dst)
        except FFmpegError as e:
            raise HTTPException(status_code=422, detail=f"Couldn't read a frame from this video: {e}")
    return FileResponse(dst, media_type="image/jpeg")


@router.get("/clips/{clip_id}/thumbnail.jpg")
async def clip_thumbnail(clip_id: int, db: Session = Depends(get_db)):
    """A frame from about 1 s into the clip (480 px wide). Cached per clip
    start time in ClipPilotData/thumbnails, so trimming makes a new one."""
    import uuid
    from app.services.media_source import MediaUnavailable, resolve
    clip = db.get(Clip, clip_id)
    video = db.get(Video, clip.video_id) if clip else None
    if not clip or not video:
        raise HTTPException(status_code=404, detail="Clip not found")
    t = clip.start_time + min(1.0, max(0.0, (clip.end_time - clip.start_time) / 3))
    dst = THUMBNAILS_DIR / f"clip_{clip_id}_{int(t * 100)}.jpg"
    if not dst.is_file():
        THUMBNAILS_DIR.mkdir(parents=True, exist_ok=True)
        for old in THUMBNAILS_DIR.glob(f"clip_{clip_id}_*.jpg"):
            try:
                old.unlink()
            except OSError:
                pass
        tmp = TEMP_DIR / f"thumb_{uuid.uuid4().hex}.jpg"
        try:
            try:
                src = await run_in_threadpool(resolve, db, video, clip.start_time, clip.end_time)
            except MediaUnavailable as e:
                raise HTTPException(status_code=409, detail=str(e))
            await run_in_threadpool(run_ffmpeg, ["-ss", f"{src.local(t):.2f}", "-i", src.path, "-frames:v", "1",
                                                 "-vf", "scale=480:-2", "-q:v", "5", str(tmp)], 60)
            os.replace(tmp, dst)
        except FFmpegError as e:
            raise HTTPException(status_code=422, detail=f"Couldn't read a frame: {e}")
        finally:
            if tmp.exists():
                tmp.unlink()
    return FileResponse(dst, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})
