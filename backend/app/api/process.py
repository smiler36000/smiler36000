"""Processing API router for ClipPilot AI.

POST starts a background analysis job (transcribe + find clips). The job
runs on the single worker thread; poll its status with GET .../status.
"""

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.orm import Session

from app.database import ProcessingJob, Project, Video, get_db
from app.api.projects import ACTIVE_JOB_STATES
from app.utils.job_manager import job_manager

router = APIRouter(tags=["process"])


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


@router.post("/{project_id}")
def start_processing(project_id: int, db: Session = Depends(get_db)):
    """Start AI processing (transcription + clip detection) for a project."""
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
