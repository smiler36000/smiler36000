"""Processing API router for ClipPilot AI."""

import asyncio
import logging
from fastapi import APIRouter, BackgroundTasks, HTTPException, Depends
from sqlalchemy.orm import Session
from starlette import status

from app.database import ProcessingJob, Project, Video, Transcript, get_db
from app.services.ai.transcription.service import transcribe_video
from app.services.video.service import process_clip
from app.utils.job_manager import JobManager

router = APIRouter(prefix="/process", tags=["process"])


@router.post("/{project_id}")
async def start_processing(
    project_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Start AI processing for a project."""
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    if project.status == "completed":
        raise HTTPException(
            status_code=400,
            detail="Project already completed. Create a new project.",
        )

    # Get the associated video
    video = db.query(Video).filter(Video.project_id == project_id).first()
    if not video:
        raise HTTPException(status_code=404, detail="No video found in project")

    # Create processing job
    job = ProcessingJob(
        project_id=project_id,
        job_type="transcribing",
        status="pending",
        progress=0,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    # Update project status
    project.status = "transcribing"
    db.commit()

    # Start background processing
    background_tasks.add_task(
        run_processing_pipeline,
        job_id=job.id,
        project_id=project_id,
        video_id=video.id,
        video_original_path=video.original_path,
        db_session_factory=lambda: db,
    )

    return {
        "job_id": job.id,
        "status": job.status,
        "message": "Processing started in background",
    }


@router.get("/{job_id}/status")
async def get_job_status(
    job_id: int,
    db: Session = Depends(get_db),
):
    """Get processing job status."""
    job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    return {
        "job_id": job.id,
        "job_type": job.job_type,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
    }


async def run_processing_pipeline(
    job_id: int,
    project_id: int,
    video_id: int,
    video_original_path: str,
    db_session_factory,
):
    """Run the full processing pipeline."""
    from sqlalchemy.orm import Session

    db = db_session_factory()

    try:
        # Step 1: Transcription
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if not job:
            return

        job.status = "transcribing"
        job.progress = 0
        db.commit()

        # Transcribe the video
        transcript = await transcribe_video(
            video_path=video_original_path,
            video_id=video_id,
            db_session_factory=lambda: db,
        )

        job.progress = 100
        job.status = "analysing"
        db.commit()

        # Step 2: Clip analysis
        from app.services.ai.clip_detection import detect_clips

        clips = await detect_clips(
            project_id=project_id,
            db_session_factory=lambda: db,
        )

        # Update clips in database
        for clip_data in clips:
            clip = Clip(
                project_id=project_id,
                video_id=video_id,
                start_time=clip_data["start_time"],
                end_time=clip_data["end_time"],
                duration=clip_data["duration"],
                title=clip_data.get("title", ""),
                score=clip_data.get("score", 0.0),
                status="pending",
            )
            db.add(clip)

        project.clip_count = len(clips)
        project.status = "analysed"
        job.status = "clipping"
        job.progress = 100
        db.commit()

    except Exception as e:
        logging.error(f"Processing pipeline error: {e}")
        job = db.query(ProcessingJob).filter(ProcessingJob.id == job_id).first()
        if job:
            job.status = "failed"
            job.message = str(e)
            db.commit()
    finally:
        db.close()