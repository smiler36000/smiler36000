"""URL import job (runs on the separate import worker, one download at a time).

pending -> downloading -> checking -> completed | failed | cancelled

On success a new project with the video is created and the user is taken to
the "Ready to analyse" screen. Analysis never starts by itself.
"""

import logging
import os
import threading
import uuid

from app.config import MAX_VIDEO_SIZE, UPLOADS_DIR
from app.database import Project, SessionLocal, UrlImport, Video
from app.services.sources import url_import as ui
from app.utils.job_manager import utcnow

logger = logging.getLogger(__name__)


def run_url_import(import_id: int, cancel: threading.Event) -> None:
    from app.api.projects import unique_project_name
    from app.services.video.service import FFmpegError, probe_video

    db = SessionLocal()
    part = None
    final_path = None
    committed = False
    conn = None
    try:
        imp = db.get(UrlImport, import_id)
        if imp is None:
            return
        if cancel.is_set():
            imp.status, imp.message, imp.completed_at = "cancelled", "Cancelled by user", utcnow()
            db.commit()
            return
        imp.status, imp.message = "downloading", "Connecting"
        db.commit()

        resp, conn, final_url, info = ui.open_video(imp.url, allow_own=imp.permission_confirmed)
        # Cancel may have been pressed while the connection was being opened
        # (DNS/TLS can take a while); don't start downloading after that.
        if cancel.is_set():
            raise ui.ImportCancelled()
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        size, _ctype = ui.check_headers(resp, MAX_VIDEO_SIZE, str(UPLOADS_DIR))
        imp.bytes_total = size
        imp.file_name = ui._filename_from(resp.headers, final_url)
        imp.message = "Downloading"
        db.commit()

        def on_progress(done, total):
            imp.bytes_done = done
            imp.progress = int(done * 100 / total) if total else 0
            db.commit()

        name = uuid.uuid4().hex
        part = str(UPLOADS_DIR / f"{name}.part.download")   # matches the startup clean-up pattern
        got, ext = ui.download(resp, part, MAX_VIDEO_SIZE, size, on_progress, cancel.is_set)
        conn.close()
        conn = None

        imp.status, imp.bytes_done, imp.progress, imp.message = "checking", got, 100, "Checking the video"
        db.commit()
        if cancel.is_set():
            raise ui.ImportCancelled()
        try:
            probe = probe_video(part)
        except FFmpegError as e:
            raise ui.UrlImportError(f"The downloaded file isn't a readable video: {e}")
        if cancel.is_set():
            raise ui.ImportCancelled()
        if not probe.get("width"):
            raise ui.UrlImportError("The downloaded file has no video stream")

        final = str(UPLOADS_DIR / f"{name}{ext}")
        os.replace(part, final)
        part = None
        final_path = final

        title = os.path.splitext(imp.file_name or "video")[0].replace("_", " ").strip() or "Imported video"
        project = Project(name=unique_project_name(db, title[:100]), status="uploaded", storage_path="")
        project.source_type = "url"
        project.source_url = imp.url[:500]
        provider_label = imp.site or {
            "youtube": "YouTube",
            "google_drive": "Google Drive",
            "dropbox": "Dropbox",
            "internet_archive": "Internet Archive",
            "wikimedia_commons": "Wikimedia Commons",
        }.get(imp.provider or "", "")
        project.source_title = (f"{provider_label}: " if provider_label else "") + (imp.file_name or "")[:250]
        db.add(project)
        db.flush()
        db.add(Video(
            project_id=project.id,
            filename=(imp.file_name or f"video{ext}")[:255],
            original_path=imp.url[:500],
            storage_path=final,
            duration=probe.get("duration") or 0.0,
            file_size=got,
            mime_type=f"video/{ext.lstrip('.')}",
        ))
        project.video_count = 1
        project.total_duration = probe.get("duration") or 0.0
        imp.project_id = project.id
        if imp.auto_analyze:
            # "Get Clips" was pressed: queue the analysis right away
            from app.database import ProcessingJob
            from app.services.pipeline import process_options
            from app.settings_store import LENGTH_PRESETS
            from app.utils.job_manager import job_manager

            job = ProcessingJob(project_id=project.id, job_type="analysis", status="pending", progress=0,
                                message="Waiting in queue")
            db.add(job)
            project.status = "queued"
            db.flush()
            if imp.length_preset in LENGTH_PRESETS:
                preset = LENGTH_PRESETS[imp.length_preset]
                process_options[job.id] = {"durations": {k: v for k, v in preset.items() if k != "label"}}
            queued_job = job.id
        else:
            queued_job = None
        imp.status, imp.completed_at = "completed", utcnow()
        imp.message = f"Imported {got / 1024 ** 2:.1f} MB" + (f" from {provider_label}" if provider_label else "")
        db.commit()
        committed = True
        if queued_job:
            from app.utils.job_manager import job_manager
            job_manager.submit("process", queued_job)
        logger.info(f"URL import {import_id}: {got} bytes from {info.get('final_host')} -> project {project.id}")
    except ui.ImportCancelled:
        db.rollback()
        _finish(db, import_id, "cancelled", "Cancelled by user")
    except ui.UrlImportError as e:
        db.rollback()
        # A failed connection/download after the user pressed Cancel is a
        # cancellation, not a failure: report it as such.
        if cancel.is_set():
            _finish(db, import_id, "cancelled", "Cancelled by user")
            return
        logger.warning(f"URL import {import_id} refused/failed: {e}")
        _finish(db, import_id, "failed", str(e))
    except Exception as e:
        db.rollback()
        if cancel.is_set():
            _finish(db, import_id, "cancelled", "Cancelled by user")
            return
        logger.exception(f"URL import {import_id} failed")
        _finish(db, import_id, "failed", f"Import failed: {str(e)[:300]}")
    finally:
        if conn is not None:
            conn.close()
        if part and os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
        # A cancel/crash after the probe but before the project was committed
        # must not leave an orphaned video in the uploads folder.
        if final_path and not committed and os.path.exists(final_path):
            try:
                os.remove(final_path)
            except OSError:
                pass
        db.close()


def _finish(db, import_id: int, status: str, message: str) -> None:
    imp = db.get(UrlImport, import_id)
    if imp is not None:
        imp.status, imp.message, imp.completed_at = status, message[:1000], utcnow()
        db.commit()
