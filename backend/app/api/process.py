"""Processing API router for ClipPilot AI.

POST starts a background analysis job (transcribe + find clips). The job
runs on the single worker thread; poll its status with GET .../status.
"""

import os
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import Clip, Export, ProcessingJob, Project, Transcript, Video, get_db
from app.api.projects import ACTIVE_JOB_STATES
from app.services.estimate import estimate_analysis, queue_ahead
from app.services.pipeline import process_options
from app.services.video.service import FFmpegError, probe_video
from app.settings_store import LENGTH_PRESETS, load_settings
from app.utils.job_manager import job_manager

# Codecs/containers a Chromium-based browser can normally play
_BROWSER_VIDEO = {"h264", "vp8", "vp9", "av1"}
_BROWSER_AUDIO = {"aac", "mp3", "opus", "vorbis", None}
_BROWSER_EXT = {".mp4", ".webm", ".mov"}


class StartRequest(BaseModel):
    retranscribe: bool = False
    # None = use Settings; or a preset from settings_store.LENGTH_PRESETS
    length_preset: Optional[Literal["short", "medium", "long"]] = None
    # Speaker detection (experimental): None = use Settings
    detect_speakers: Optional[bool] = None
    num_speakers: Optional[int] = Field(None, ge=1, le=8)       # None = detect automatically
    # How many clips to look for (None = Settings.max_clips). Fewer are
    # returned when the video doesn't have that many good, distinct moments.
    clip_count: Optional[int] = Field(None, ge=1, le=50)
    # Keep every existing clip and look for additional ones
    keep_existing: bool = False
    processing_mode: Optional[Literal["fast", "balanced", "high"]] = None

router = APIRouter(tags=["process"])


def speaker_status(db, videos) -> dict:
    """For the "Ready to analyse" screen: can speakers be detected, and was it done already?"""
    from app.services.ai import speakers
    from app.services.estimate import SPEAKER_RATE

    infos = []
    for v in videos:
        t = db.query(Transcript).filter(Transcript.video_id == v.id).first()
        infos.append(t.speaker_info if t is not None and t.speaker_segments is not None else None)
    total = sum(v.duration or 0 for v in videos)
    return {
        "available": speakers.available(),
        "default_on": load_settings().detect_speakers,
        "done": all(i is not None for i in infos),
        "found": [i.get("num_speakers") for i in infos if i],
        "extra_seconds": round(total * SPEAKER_RATE),
    }


def job_to_dict(job: ProcessingJob) -> dict:
    return {
        "job_id": job.id,
        "project_id": job.project_id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
    }


@router.get("/preview/{project_id}")
async def analysis_preview(project_id: int, retranscribe: bool = False, db: Session = Depends(get_db)):
    """Everything the "Ready to analyse" screen shows. Starts nothing."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    videos = db.query(Video).filter(Video.project_id == project_id).order_by(Video.id).all()
    if not videos:
        raise HTTPException(status_code=400, detail="This project has no video yet")

    video_info = []
    for v in videos:
        try:
            info = await run_in_threadpool(probe_video, v.storage_path)
        except FFmpegError as e:
            info = {"error": str(e)}
        vcodec = next((s["codec"] for s in info.get("streams", []) if s["type"] == "video"), None)
        acodec = next((s["codec"] for s in info.get("streams", []) if s["type"] == "audio"), None)
        ext = os.path.splitext(v.storage_path)[1].lower()
        video_info.append({
            "id": v.id,
            "filename": v.filename,
            "duration": v.duration,
            "file_size": v.file_size,
            "width": info.get("width"),
            "height": info.get("height"),
            "video_codec": vcodec,
            "audio_codec": acodec,
            "has_audio": bool(info.get("has_audio")),
            "file_ok": "error" not in info,
            "browser_playable_likely": vcodec in _BROWSER_VIDEO and acodec in _BROWSER_AUDIO and ext in _BROWSER_EXT,
            "media_mode": v.media_mode or "full",
            "stream_url": f"/api/media/videos/{v.id}",
            "thumbnail_url": f"/api/media/videos/{v.id}/thumbnail.jpg",
        })

    settings = load_settings()
    clips = db.query(Clip).filter(Clip.project_id == project_id).all()
    replaceable = 0
    for c in clips:
        has_export = db.query(Export.id).filter(Export.clip_id == c.id).first() is not None
        if c.status == "pending" and not c.user_edited and not has_export:
            replaceable += 1
    active = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.project_id == project_id, ProcessingJob.status.in_(ACTIVE_JOB_STATES))
        .first()
    )
    return {
        "project_id": project.id,
        "title": project.source_title or project.name,
        "project_name": project.name,
        "source": {"url": project.source_url, "title": project.source_title} if project.source_url else None,
        "total_duration": sum(v.duration or 0 for v in videos),
        "videos": video_info,
        "can_analyse": all(v["has_audio"] and v["file_ok"] for v in video_info) and active is None,
        "already_running_job": active.id if active else None,
        "estimate": estimate_analysis(db, project, videos, settings.whisper_model, retranscribe),
        "speakers": speaker_status(db, videos),
        "queue_ahead": queue_ahead(db, exclude_project=project_id),
        "existing_clips": {"total": len(clips), "replaceable": replaceable, "kept": len(clips) - replaceable},
        "length_presets": {k: v["label"] for k, v in LENGTH_PRESETS.items()},
        "settings": {
            "min_clip_duration": settings.min_clip_duration,
            "max_clip_duration": settings.max_clip_duration,
            "max_clips": settings.max_clips,
        },
    }


@router.post("/{project_id}")
def start_processing(project_id: int, body: Optional[StartRequest] = None, db: Session = Depends(get_db)):
    """Start AI processing (transcription + clip detection) for a project.

    Only called when the user presses "Start AI Analysis". By default a saved
    transcript made with the same Whisper model is reused; send
    {"retranscribe": true} to transcribe again."""
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    if not db.query(Video.id).filter(Video.project_id == project_id).first():
        raise HTTPException(status_code=400, detail="Upload a video to this project first")

    active = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.project_id == project_id, ProcessingJob.status.in_(ACTIVE_JOB_STATES))
        .first()
    )
    if active:
        raise HTTPException(status_code=409, detail=f"Project is already being processed (job {active.id})")

    job = ProcessingJob(
        project_id=project_id,
        job_type="analysis",
        status="pending",
        progress=0,
        message="Waiting in queue",
    )
    db.add(job)
    project.status = "queued"
    db.commit()
    db.refresh(job)

    opts = {}
    if body is not None and body.retranscribe:
        opts["retranscribe"] = True
    if body is not None and body.length_preset:
        preset = LENGTH_PRESETS[body.length_preset]
        opts["durations"] = {k: v for k, v in preset.items() if k != "label"}
    if body is not None and body.detect_speakers is not None:
        opts["detect_speakers"] = body.detect_speakers
    if body is not None and body.num_speakers:
        opts["num_speakers"] = body.num_speakers
    if body is not None and body.clip_count:
        opts["clip_count"] = body.clip_count
    if body is not None and body.keep_existing:
        opts["keep_existing"] = True
    if body is not None and body.processing_mode:
        opts["processing_mode"] = body.processing_mode
    job.options = dict(opts) or None     # kept on the job so a resumed job runs the same way
    db.commit()
    if opts:
        process_options[job.id] = opts
    job_manager.submit("process", job.id)
    return {**job_to_dict(job), "message": "Processing queued"}


@router.get("/{job_id}/status")
def get_job_status(job_id: int, db: Session = Depends(get_db)):
    """Get processing job status and progress (0-100)."""
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_to_dict(job)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: int, db: Session = Depends(get_db)):
    """Cancel a queued or running processing job."""
    job = db.get(ProcessingJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in ACTIVE_JOB_STATES:
        raise HTTPException(status_code=400, detail=f"Job is already {job.status}")
    if not job_manager.cancel("process", job_id):
        raise HTTPException(status_code=409, detail="Job is not running in this server process")
    return {"job_id": job_id, "message": "Cancellation requested"}
