"""Processing history and storage usage.

GET /api/history?limit=100   analysis and export jobs, newest first
GET /api/storage             disk space used by ClipPilot's folders on D:
"""

import os
import re
import shutil

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import (
    CLIPPILOT_STORAGE,
    DATABASE_PATH,
    EXPORTS_DIR,
    MODELS_DIR,
    TEMP_DIR,
    THUMBNAILS_DIR,
    UPLOADS_DIR,
)
from app.api.auth import current_user
from app.config import AUTH_ENABLED
from app.database import Clip, Export, ProcessingJob, Project, get_db
from app.services.accounts import CurrentUser

router = APIRouter(tags=["history"])

_ASPECT = re.compile(r"_(9x16|1x1|16x9)\.mp4$", re.IGNORECASE)


def _seconds(start, end):
    return round((end - start).total_seconds(), 1) if start and end else None


@router.get("/history")
def history(limit: int = 100, db: Session = Depends(get_db)):
    limit = max(1, min(limit, 500))
    items = []
    for j in db.query(ProcessingJob).order_by(ProcessingJob.id.desc()).limit(limit).all():
        p = db.get(Project, j.project_id)
        items.append({
            "kind": "analysis",
            "id": j.id,
            "project_id": j.project_id,
            "project_name": p.name if p else "(deleted project)",
            "status": j.status,
            "message": j.message,
            "whisper_model": j.whisper_model,
            "transcript_reused": bool(j.transcript_reused),
            "video_seconds": p.total_duration if p else None,
            "created_at": j.created_at,
            "started_at": j.started_at,
            "completed_at": j.completed_at,
            "took_seconds": _seconds(j.started_at, j.completed_at),
        })
    for e in db.query(Export).order_by(Export.id.desc()).limit(limit).all():
        c = db.get(Clip, e.clip_id)
        p = db.get(Project, c.project_id) if c else None
        m = _ASPECT.search(e.export_path or "")
        items.append({
            "kind": "export",
            "id": e.id,
            "clip_id": e.clip_id,
            "project_id": p.id if p else None,
            "project_name": p.name if p else "(deleted project)",
            "clip_title": c.title if c else None,
            "aspect_ratio": m.group(1).replace("x", ":") if m else None,
            "status": e.status,
            "message": e.message,
            "file_exists": bool(e.export_path) and os.path.isfile(e.export_path),
            "created_at": e.created_at,
            "completed_at": e.completed_at,
            "took_seconds": _seconds(e.created_at, e.completed_at),
        })
    items.sort(key=lambda i: str(i["created_at"] or ""), reverse=True)
    return items[:limit]


def _folder_size(path) -> tuple:
    total, count = 0, 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
                count += 1
            except OSError:
                pass
    return total, count


@router.get("/storage")
def storage(user: CurrentUser = Depends(current_user)):
    if AUTH_ENABLED and not user.is_admin:     # server folders are the administrator's business
        usage = shutil.disk_usage(CLIPPILOT_STORAGE)
        return {"folders": {}, "drive": {"path": "", "free_bytes": usage.free, "total_bytes": usage.total}}
    folders = {
        "uploads": UPLOADS_DIR,
        "exports": EXPORTS_DIR,
        "models": MODELS_DIR,
        "thumbnails": THUMBNAILS_DIR,
        "temp": TEMP_DIR,
        "working": CLIPPILOT_STORAGE / "working",   # audio + clip sections (low-storage mode)
        "backups": CLIPPILOT_STORAGE / "backups",
    }
    result = {}
    for name, path in folders.items():
        size, count = _folder_size(path) if path.is_dir() else (0, 0)
        result[name] = {"path": str(path), "bytes": size, "files": count}
    db_bytes = sum(
        os.path.getsize(p) for p in (str(DATABASE_PATH), f"{DATABASE_PATH}-wal") if os.path.isfile(p)
    )
    result["database"] = {"path": str(DATABASE_PATH), "bytes": db_bytes, "files": 1}
    usage = shutil.disk_usage(CLIPPILOT_STORAGE)
    return {
        "folders": result,
        "drive": {"path": str(CLIPPILOT_STORAGE.anchor or CLIPPILOT_STORAGE), "free_bytes": usage.free, "total_bytes": usage.total},
    }
