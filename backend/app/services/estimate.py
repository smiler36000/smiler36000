"""Processing-time estimates for the "Ready to analyse" screen.

Estimates come from this computer's own history: the median seconds of
processing per second of video over recent completed jobs that used the
same Whisper model (and actually transcribed). Until there is history for
a model, a starting rate is used and labelled as such:

    tiny  0.30 s per video second  - measured on this laptop (2026-12-01)
    base  0.60                     - rough default, not yet measured
    small 1.30                     - rough default, not yet measured

These are estimates, shown as a range; real time depends on what else the
computer is doing.
"""

import statistics
from typing import Optional

from app.config import WHISPER_MODELS_DIR
from app.database import ProcessingJob, Project, Export, Transcript

STARTING_RATES = {"tiny": 0.30, "base": 0.60, "small": 1.30}
MEASURED_DEFAULT = {"tiny"}           # which starting rates were measured here
MODEL_SIZES_MB = {"tiny": 75, "base": 145, "small": 485}
OVERHEAD_SECONDS = 8                  # model load + probing + clip detection
DETECTION_ONLY_SECONDS = 4            # when the saved transcript is reused
HISTORY_JOBS = 10
SPEAKER_RATE = 0.23                   # speaker detection, s per video second (measured here, 2026-12-02)


def model_downloaded(model: str) -> bool:
    folder = WHISPER_MODELS_DIR / f"models--Systran--faster-whisper-{model}" / "snapshots"
    return folder.is_dir() and any(folder.glob("*/model.bin"))


def processing_rate(db, model: str) -> tuple:
    """(seconds of processing per second of video, basis, sample count)."""
    jobs = (
        db.query(ProcessingJob)
        .filter(
            ProcessingJob.status == "completed",
            ProcessingJob.whisper_model == model,
            ProcessingJob.transcript_reused.is_(False),
            ProcessingJob.started_at.isnot(None),
            ProcessingJob.completed_at.isnot(None),
        )
        .order_by(ProcessingJob.id.desc())
        .limit(HISTORY_JOBS * 3)
        .all()
    )
    ratios = []
    for j in jobs:
        project = db.get(Project, j.project_id)
        duration = project.total_duration if project else 0
        if duration and duration >= 20:
            # speaker detection time isn't transcription time
            seconds = (j.completed_at - j.started_at).total_seconds() - (j.speaker_seconds or 0)
            if seconds > 0:
                ratios.append(seconds / duration)
        if len(ratios) >= HISTORY_JOBS:
            break
    if ratios:
        return statistics.median(ratios), "history", len(ratios)
    basis = "measured_default" if model in MEASURED_DEFAULT else "rough_default"
    return STARTING_RATES.get(model, 1.0), basis, 0


def queue_ahead(db, exclude_project: Optional[int] = None) -> dict:
    jobs = db.query(ProcessingJob).filter(ProcessingJob.status.in_(["pending", "transcribing", "analysing"]))
    if exclude_project is not None:
        jobs = jobs.filter(ProcessingJob.project_id != exclude_project)
    exports = db.query(Export).filter(Export.status.in_(["pending", "processing"]))
    return {"analyses": jobs.count(), "exports": exports.count()}


def estimate_analysis(db, project: Project, videos: list, model: str, retranscribe: bool = False) -> dict:
    total = sum(v.duration or 0 for v in videos)
    reusable = not retranscribe and all(
        (t := db.query(Transcript).filter(Transcript.video_id == v.id).first()) is not None
        and t.segments
        and (t.whisper_model or "tiny") == model
        for v in videos
    )
    rate, basis, samples = processing_rate(db, model)
    if reusable:
        seconds = DETECTION_ONLY_SECONDS + total * 0.01
        basis = "transcript_reused"
    else:
        seconds = OVERHEAD_SECONDS + total * rate
    return {
        "seconds": round(seconds),
        "low": round(seconds * 0.7),
        "high": round(seconds * 1.5),
        "basis": basis,                # history | measured_default | rough_default | transcript_reused
        "history_samples": samples,
        "rate_per_video_second": round(rate, 3),
        "transcript_reusable": reusable,
        "model": model,
        "model_downloaded": model_downloaded(model),
        "model_download_mb": MODEL_SIZES_MB.get(model),
    }
