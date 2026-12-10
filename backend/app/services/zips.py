""".zip downloads built in the background (server mode, Phase B).

On a shared server a multi-GB .zip built inside a web request would tie up
the server and time out behind a proxy. Instead the request queues a ZipJob
on the light lane; the browser shows progress and downloads the finished
file, which is kept for CLIPPILOT_ZIP_KEEP_HOURS (24 h) and then deleted.
Only files that already exist are packed; nothing is rendered here.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import zipfile
from datetime import timedelta
from typing import List, Optional, Tuple

from fastapi import HTTPException

from app import config
from app.config import MIN_FREE_BYTES, TEMP_DIR
from app.utils.job_manager import utcnow, _naive

logger = logging.getLogger(__name__)
ZIPS_DIR = TEMP_DIR / "zips"


def collect(db, spec: dict) -> Tuple[str, List[tuple]]:
    """What goes in the zip, read through `db` (a user's session, so only
    their own files can ever be included)."""
    from app.api.gallery import zip_items

    if spec.get("package_id") is not None:
        from app.database import YouTubePackage
        p = db.get(YouTubePackage, int(spec["package_id"]))
        if p is None:
            raise HTTPException(status_code=404, detail="Package not found")
        if p.status != "completed" or not p.folder or not os.path.isdir(p.folder):
            raise HTTPException(status_code=409, detail="The package isn't ready.")
        items = [(os.path.join(p.folder, n), n, None) for n in sorted(os.listdir(p.folder))
                 if os.path.isfile(os.path.join(p.folder, n))]
        return os.path.basename(p.folder), items
    return zip_items(db, spec.get("clip_ids"), spec.get("project_id"), bool(spec.get("completed")),
                     bool(spec.get("videos_only")))


def check_space(items: List[tuple]) -> int:
    size = sum(os.path.getsize(p) for p, _n, _t in items if p and os.path.isfile(p))
    ZIPS_DIR.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(str(ZIPS_DIR)).free - size < MIN_FREE_BYTES:
        raise HTTPException(status_code=507, detail="Not enough free space on the server to build the zip right now.")
    return size


def zip_to_dict(z) -> dict:
    return {
        "id": z.id, "label": z.label, "status": z.status, "progress": z.progress, "message": z.message,
        "size": z.size, "created_at": z.created_at.isoformat() if z.created_at else None,
        "completed_at": z.completed_at.isoformat() if z.completed_at else None,
        "download_url": f"/api/gallery/zip-jobs/{z.id}/download" if z.status == "completed" else None,
    }


def run_zip_job(zip_id: int, cancel: threading.Event) -> None:
    from app.database import SessionLocal, ZipJob, user_session

    db = SessionLocal()
    part = None
    try:
        z = db.get(ZipJob, zip_id)
        if z is None:
            return
        if cancel.is_set():
            z.status, z.message, z.completed_at = "cancelled", "Cancelled by user", utcnow()
            db.commit()
            return
        z.status, z.progress, z.message = "processing", 0, "Packing files"
        db.commit()
        udb = user_session(z.owner_id) if z.owner_id is not None else SessionLocal()
        try:
            _label, items = collect(udb, z.spec or {})
        finally:
            udb.close()
        total = check_space(items) or 1
        ZIPS_DIR.mkdir(parents=True, exist_ok=True)
        final = ZIPS_DIR / f"zip_{zip_id}.zip"
        part = str(final) + ".part"
        done = 0
        with zipfile.ZipFile(part, "w", zipfile.ZIP_STORED) as out:   # MP4/JPG are already compressed
            for path, name, text in items:
                if cancel.is_set():
                    raise InterruptedError()
                if path:
                    if not os.path.isfile(path):
                        continue
                    out.write(path, arcname=name)
                    done += os.path.getsize(path)
                else:
                    out.writestr(name, text)
                pct = min(99, int(done * 100 / total))
                if pct >= z.progress + 5:
                    z.progress = pct
                    db.commit()
        os.replace(part, final)
        part = None
        z.path, z.size = str(final), os.path.getsize(final)
        z.status, z.progress, z.completed_at = "completed", 100, utcnow()
        z.message = f"Ready to download ({z.size / 1024 ** 2:.1f} MB). Kept for {config.ZIP_KEEP_HOURS:.0f} hours."
        db.commit()
    except InterruptedError:
        db.rollback()
        _end(db, zip_id, "cancelled", "Cancelled by user")
    except HTTPException as e:
        db.rollback()
        _end(db, zip_id, "failed", str(e.detail))
    except Exception as e:
        logger.exception(f"Zip job {zip_id} failed")
        db.rollback()
        _end(db, zip_id, "failed", f"Could not build the zip: {e}"[:1000])
    finally:
        if part and os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
        db.close()


def _end(db, zip_id: int, status: str, message: str) -> None:
    from app.database import ZipJob
    z = db.get(ZipJob, zip_id)
    if z is not None:
        z.status, z.message, z.completed_at = status, message, utcnow()
        db.commit()


def remove_expired(now=None) -> int:
    """Delete finished .zip files older than ZIP_KEEP_HOURS. The job row
    stays (status "expired") so the user sees what happened."""
    from app.database import SessionLocal, ZipJob

    now = _naive(now or utcnow())
    cutoff = now - timedelta(hours=config.ZIP_KEEP_HOURS)
    removed = 0
    with SessionLocal() as db:
        for z in db.query(ZipJob).filter(ZipJob.status == "completed"):
            if z.completed_at is not None and _naive(z.completed_at) < cutoff:
                if z.path and os.path.isfile(z.path):
                    try:
                        os.remove(z.path)
                    except OSError:
                        continue
                z.status, z.path, z.message = "expired", None, "Expired: prepare the download again."
                removed += 1
        db.commit()
    return removed


def latest_jobs(db, limit: int = 10) -> List[dict]:
    from app.database import ZipJob
    return [zip_to_dict(z) for z in db.query(ZipJob).order_by(ZipJob.id.desc()).limit(limit)]


def file_for_download(db, zip_id: int) -> Tuple[str, str]:
    from app.database import ZipJob
    z = db.get(ZipJob, zip_id)
    if z is None:
        raise HTTPException(status_code=404, detail="Download not found")
    if z.status != "completed" or not z.path or not os.path.isfile(z.path):
        raise HTTPException(status_code=409, detail="This download isn't ready (or has expired).")
    return z.path, f"{z.label}.zip"


def queue_zip(db, spec: dict) -> dict:
    """Check what the user asked for exists and fits, then queue it."""
    from app.database import ZipJob
    from app.utils.job_manager import light_manager

    label, items = collect(db, spec)
    check_space(items)
    z = ZipJob(spec=spec, label=label[:200] or "clippilot", status="pending", progress=0, message="Waiting in queue")
    db.add(z)
    db.commit()
    db.refresh(z)
    light_manager.submit("zip", z.id)
    db.refresh(z)
    return zip_to_dict(z)


def expire_on_start() -> Optional[int]:
    try:
        return remove_expired()
    except Exception:
        logger.exception("Could not remove expired zip files")
        return None
