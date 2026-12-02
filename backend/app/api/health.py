"""Health check API router."""

from fastapi import APIRouter

from app.config import FFMPEG_EXE, CLIPPILOT_STORAGE, WHISPER_MODEL_SIZE
from app.utils.job_manager import job_manager

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check():
    """Health check, plus the paths and model the backend is using."""
    return {
        "status": "healthy",
        "ffmpeg": str(FFMPEG_EXE),
        "storage": str(CLIPPILOT_STORAGE),
        "whisper_model": WHISPER_MODEL_SIZE,
        "worker_busy": job_manager.is_busy(),
    }
