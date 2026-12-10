"""YouTube import job (separate import worker, one download at a time).

pending -> downloading -> checking -> completed | failed | cancelled

On success a project with the video is created.  When "Get Clips" was
pressed (``auto_analyze``) the analysis job is queued straight away with the
chosen clip-length preset.  A video only counts as retrieved once the actual
file exists and FFprobe has read a video stream from it.
"""

import logging
import os
import threading
import uuid

from app.config import UPLOADS_DIR
from app.database import Project, SessionLocal, UrlImport, Video
from app.services.sources import youtube_download as yd
from app.utils.job_manager import utcnow

logger = logging.getLogger(__name__)


def run_url_import(import_id: int, cancel: threading.Event) -> None:
    from app.api.projects import unique_project_name
    from app.services.video.service import FFmpegError, probe_video

    db = SessionLocal()
    work_dir = None
    final_path = None
    committed = False
    try:
        imp = db.get(UrlImport, import_id)
        if imp is None:
            return
        if cancel.is_set():
            imp.status, imp.message, imp.completed_at = "cancelled", "Cancelled by user", utcnow()
            db.commit()
            return
        imp.status, imp.message = "downloading", "Contacting YouTube"
        db.commit()

        last = {"pct": -1}

        def on_progress(done, total):
            pct = int(done * 100 / total) if total else 0
            if pct == last["pct"] and imp.bytes_done and done - imp.bytes_done < 4 * 1024 ** 2:
                return   # don't hammer SQLite on every chunk
            last["pct"] = pct
            imp.bytes_done, imp.bytes_total, imp.progress = done, total, min(pct, 99)
            imp.message = "Downloading from YouTube"
            db.commit()

        mode = choose_mode(imp, cancel)
        audio_first = mode == "audio_first"
        imp.retrieval_mode = mode
        imp.message = ("Downloading the audio only (clip sections are fetched after analysis)"
                       if audio_first else "Downloading from YouTube")
        db.commit()
        result = yd.download(imp.url, on_progress, cancel.is_set, audio_only=audio_first)
        work_dir = result["work_dir"]
        meta = result["info"]
        got = result["bytes"]

        imp.status, imp.bytes_done, imp.progress, imp.message = "checking", got, 100, "Checking the video with FFprobe"
        imp.file_name = ((meta.get("title") or "YouTube video")[:190])
        db.commit()
        if cancel.is_set():
            raise yd.RetrievalCancelled()
        try:
            probe = probe_video(result["path"])
        except FFmpegError as e:
            raise yd.YouTubeRetrievalError(f"The downloaded file isn't a readable video: {e}")
        if not audio_first and not probe.get("width"):
            raise yd.YouTubeRetrievalError("The downloaded file has no video stream.")
        if not probe.get("has_audio"):
            raise yd.YouTubeRetrievalError("The downloaded video has no audio track, so there's nothing to transcribe.")
        from app.services import quotas
        limit = quotas.max_video_seconds(imp.owner_id)
        if limit and (probe.get("duration") or 0) > limit + 1:
            raise yd.YouTubeRetrievalError(
                f"This video is {quotas.fmt_minutes(probe['duration'] / 60)} long. Videos on this server can be up to "
                f"{quotas.fmt_minutes(limit / 60)}.")
        if cancel.is_set():
            raise yd.RetrievalCancelled()

        ext = os.path.splitext(result["path"])[1].lower() or (".m4a" if audio_first else ".mp4")
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        final = str(UPLOADS_DIR / f"{uuid.uuid4().hex}{ext}")
        os.replace(result["path"], final)      # same drive: a move, not a copy
        final_path = final
        yd.cleanup(work_dir)
        work_dir = None

        title = (meta.get("title") or "YouTube video").strip()
        project = Project(name=unique_project_name(db, title[:100], imp.owner_id), status="uploaded",
                          storage_path="", owner_id=imp.owner_id)
        project.source_type = "youtube"
        project.source_url = imp.url[:500]
        project.source_video_id = meta.get("video_id")
        channel = meta.get("channel")
        project.source_title = (title + (f" — {channel}" if channel else ""))[:250]
        db.add(project)
        db.flush()
        db.add(Video(
            project_id=project.id,
            filename=f"{title[:200]}{ext}",
            original_path=imp.url[:500],
            storage_path=final,
            duration=probe.get("duration") or 0.0,
            file_size=got,
            mime_type=f"{'audio' if audio_first else 'video'}/{ext.lstrip('.')}",
            media_mode=mode,
            source_url=imp.url[:500],
        ))
        project.video_count = 1
        project.total_duration = probe.get("duration") or 0.0
        imp.project_id = project.id

        queued_job = None
        if imp.auto_analyze:
            from app.database import ProcessingJob
            from app.services.pipeline import process_options
            from app.settings_store import LENGTH_PRESETS

            job = ProcessingJob(project_id=project.id, job_type="analysis", status="pending", progress=0,
                                message="Waiting in queue")
            db.add(job)
            project.status = "queued"
            db.flush()
            if imp.length_preset in LENGTH_PRESETS:
                preset = LENGTH_PRESETS[imp.length_preset]
                process_options[job.id] = {"durations": {k: v for k, v in preset.items() if k != "label"}}
            if imp.analysis_options:
                process_options[job.id] = {**process_options.get(job.id, {}), **imp.analysis_options}
            job.options = dict(process_options.get(job.id) or {}) or None   # survives a restart
            queued_job = job.id
        imp.status, imp.completed_at = "completed", utcnow()
        imp.message = (f"Retrieved the audio ({got / 1024 ** 2:.1f} MB); clip sections are fetched after analysis"
                       if audio_first else
                       f"Retrieved {got / 1024 ** 2:.1f} MB from YouTube ({probe.get('width')}×{probe.get('height')})")
        db.commit()
        committed = True
        if queued_job:
            from app.utils.job_manager import QueueRejected, job_manager
            try:
                job_manager.submit("process", queued_job)
            except QueueRejected as e:     # a limit was reached: the job row shows why
                logger.info(f"YouTube import {import_id}: analysis not queued: {e.detail}")
        logger.info(f"YouTube import {import_id}: {got} bytes -> project {project.id}")
    except yd.RetrievalCancelled:
        db.rollback()
        _finish(db, import_id, "cancelled", "Cancelled by user")
    except yd.YouTubeRetrievalError as e:
        db.rollback()
        if cancel.is_set():
            _finish(db, import_id, "cancelled", "Cancelled by user")
            return
        logger.warning(f"YouTube import {import_id} failed: {e}")
        _finish(db, import_id, "failed", str(e))
    except Exception as e:
        db.rollback()
        if cancel.is_set():
            _finish(db, import_id, "cancelled", "Cancelled by user")
            return
        logger.exception(f"YouTube import {import_id} failed")
        _finish(db, import_id, "failed", f"Import failed: {str(e)[:300]}")
    finally:
        if work_dir:
            yd.cleanup(work_dir)
        # A cancel/crash after the probe but before the project was committed
        # must not leave an orphaned video in the uploads folder.
        if final_path and not committed and os.path.exists(final_path):
            try:
                os.remove(final_path)
            except OSError:
                pass
        db.close()


def choose_mode(imp, cancel) -> str:
    """full | audio_first.  "auto" picks audio-first for long or large videos,
    where downloading the whole picture would waste storage."""
    from app.config import AUDIO_FIRST_MIN_BYTES, AUDIO_FIRST_MIN_SECONDS

    wanted = (imp.retrieval_mode or "auto").lower()
    if wanted in ("full", "audio_first"):
        return wanted
    try:
        summary = yd.inspect(imp.url)
    except yd.YouTubeRetrievalError:
        return "full"            # the download itself will report the real problem
    if cancel.is_set():
        raise yd.RetrievalCancelled()
    duration = summary.get("duration") or 0
    est = summary.get("estimated_bytes") or 0
    return "audio_first" if duration >= AUDIO_FIRST_MIN_SECONDS or est >= AUDIO_FIRST_MIN_BYTES else "full"


def _finish(db, import_id: int, status: str, message: str) -> None:
    imp = db.get(UrlImport, import_id)
    if imp is not None:
        imp.status, imp.message, imp.completed_at = status, message[:1000], utcnow()
        db.commit()
