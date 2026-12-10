"""Per-user limits for server mode (Phase B).

Desktop mode (CLIPPILOT_AUTH off) has none of these: everything behaves as
before. In server mode each account gets, by default (see app/config.py):

- uploads up to 500 MB and 30 minutes per video;
- 5 GB of storage (videos, exports, packages, thumbnails);
- 120 minutes of video analysed per day (UTC);
- 30 jobs waiting or running at once;
- Whisper tiny or base only;
- 600 API requests a minute, 120 of them changes (POST/PUT/PATCH/DELETE).

Administrators are exempt from the storage, daily and queue limits (it's
their server), but not from the request rate limit.
Every refusal says which limit was reached and what to do about it.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Dict, Optional

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app import config
from app.utils.job_manager import QueueRejected

GB = 1024 ** 3
MB = 1024 ** 2


def fmt_size(b: float) -> str:
    if b >= GB:
        return f"{b / GB:.2f} GB"
    if b >= MB:
        return f"{b / MB:.1f}".rstrip("0").rstrip(".") + " MB"
    return f"{b / 1024:.0f} KB"


def fmt_minutes(m: float) -> str:
    return f"{m * 60:.0f} seconds" if m < 2 else f"{m:.0f} minutes"


def enabled() -> bool:
    return config.LIMITS_ENABLED


def _is_admin(owner_id: Optional[int]) -> bool:
    if owner_id is None:
        return False
    from app.database import SessionLocal, User
    with SessionLocal() as db:
        u = db.get(User, owner_id)
        return u is not None and u.role == "admin"


def applies_to(owner_id: Optional[int]) -> bool:
    return enabled() and owner_id is not None and not _is_admin(owner_id)


# ---------------------------------------------------------------- storage

_storage_cache: Dict[int, tuple] = {}
_STORAGE_TTL = 30.0


def _file_size(path: Optional[str]) -> int:
    try:
        return os.path.getsize(path) if path and os.path.isfile(path) else 0
    except OSError:
        return 0


def _folder_size(path) -> int:
    total = 0
    try:
        for root, _dirs, files in os.walk(str(path)):
            for f in files:
                total += _file_size(os.path.join(root, f))
    except OSError:
        pass
    return total


def storage_used(owner_id: int, fresh: bool = False) -> int:
    """Bytes of files on disk that belong to this user."""
    hit = _storage_cache.get(owner_id)
    if hit and not fresh and time.monotonic() - hit[0] < _STORAGE_TTL:
        return hit[1]
    from app.database import Clip, Export, Video, VideoSegment, YouTubePackage, user_session
    from app.services.studio import thumbnails as th

    db = user_session(owner_id)
    try:
        total = 0
        seen = set()
        for (path,) in db.query(Video.storage_path):
            if path not in seen:
                seen.add(path)
                total += _file_size(path)
        for (path,) in db.query(VideoSegment.path):
            if path not in seen:
                seen.add(path)
                total += _file_size(path)
        for (path,) in db.query(Export.export_path).filter(Export.status == "completed"):
            if path and path not in seen:
                seen.add(path)
                total += _file_size(path)
        for (folder,) in db.query(YouTubePackage.folder).filter(YouTubePackage.folder.isnot(None)):
            total += _folder_size(folder)
        for (cid,) in db.query(Clip.id):
            d = th.clip_dir(cid)
            if os.path.isdir(d):
                total += _folder_size(d)
    finally:
        db.close()
    _storage_cache[owner_id] = (time.monotonic(), total)
    return total


def storage_quota() -> int:
    return int(config.STORAGE_QUOTA_GB * GB)


def check_storage(owner_id: Optional[int], incoming: int = 0) -> None:
    if not applies_to(owner_id):
        return
    used = storage_used(owner_id, fresh=incoming > 0)
    quota = storage_quota()
    if used + incoming > quota:
        raise QueueRejected(507, (
            f"Your storage is full: {fmt_size(used)} of {fmt_size(quota)} used. "
            "Delete projects or exports you no longer need, then try again."))


# ---------------------------------------------------------------- uploads

def max_upload_bytes(owner_id: Optional[int] = None) -> int:
    if applies_to(owner_id) or (enabled() and owner_id is None):
        return min(config.MAX_VIDEO_SIZE, int(config.MAX_UPLOAD_MB * MB))
    return config.MAX_VIDEO_SIZE


def upload_limit_text(owner_id: Optional[int] = None) -> str:
    return fmt_size(max_upload_bytes(owner_id))


def check_upload_progress(owner_id: Optional[int], size: int) -> None:
    """Called while an upload streams in."""
    if size > max_upload_bytes(owner_id):
        raise HTTPException(status_code=413, detail=f"File too large. Maximum size: {upload_limit_text(owner_id)}")
    if applies_to(owner_id):
        cached = _storage_cache.get(owner_id)
        used = cached[1] if cached else storage_used(owner_id)
        if used + size > storage_quota():
            raise HTTPException(status_code=507, detail=(
                f"This upload would go over your {fmt_size(storage_quota())} storage limit "
                f"({fmt_size(used)} used). Delete projects you no longer need, then try again."))


def max_video_seconds(owner_id: Optional[int] = None) -> Optional[float]:
    return config.MAX_VIDEO_MINUTES * 60 if applies_to(owner_id) else None


def check_video_duration(owner_id: Optional[int], seconds: float) -> None:
    limit = max_video_seconds(owner_id)
    if limit and seconds and seconds > limit + 1:
        raise HTTPException(status_code=413, detail=(
            f"This video is {fmt_minutes(seconds / 60)} long. Videos on this server can be up to "
            f"{fmt_minutes(config.MAX_VIDEO_MINUTES)}: trim it first, or split it into parts."))


# ---------------------------------------------------------------- daily analysis

def _today_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def processing_minutes_today(owner_id: int, exclude_job: Optional[int] = None) -> float:
    """Minutes of video analysed (or being analysed) today. Failed and
    cancelled runs don't count."""
    from app.database import ProcessingJob, Video, user_session

    db = user_session(owner_id)
    try:
        q = db.query(ProcessingJob).filter(ProcessingJob.created_at >= _today_start().replace(tzinfo=None),
                                           ProcessingJob.status.notin_(["failed", "cancelled"]))
        total = 0.0
        for job in q:
            if job.id == exclude_job:
                continue
            total += sum(d or 0 for (d,) in db.query(Video.duration).filter(Video.project_id == job.project_id))
        return total / 60
    finally:
        db.close()


def check_processing(db, owner_id: Optional[int], job_id: int) -> None:
    if not applies_to(owner_id):
        return
    from app.database import ProcessingJob, Video

    job = db.get(ProcessingJob, job_id)
    if job is None:
        return
    need = sum(d or 0 for (d,) in db.query(Video.duration).filter(Video.project_id == job.project_id)) / 60
    used = processing_minutes_today(owner_id, exclude_job=job_id)
    limit = config.DAILY_PROCESSING_MINUTES
    if used + need > limit + 0.01:
        left = max(0.0, limit - used)
        raise QueueRejected(429, (
            f"Daily analysis limit reached: {fmt_minutes(used)} of {fmt_minutes(limit)} of video used today, "
            f"and this one needs {fmt_minutes(need)}. {fmt_minutes(left)} left; the limit resets at midnight UTC."))


# ---------------------------------------------------------------- Whisper

def allowed_whisper_model(requested: str) -> str:
    """The model to use: the one asked for if allowed here, else the largest allowed."""
    if not enabled():
        return requested
    allowed = config.ALLOWED_WHISPER_MODELS or ["tiny"]
    if requested in allowed:
        return requested
    order = ["tiny", "base", "small", "medium", "large"]
    return max(allowed, key=lambda m: order.index(m) if m in order else -1)


def check_whisper_setting(model: str) -> None:
    if enabled() and model not in (config.ALLOWED_WHISPER_MODELS or ["tiny"]):
        raise HTTPException(status_code=400, detail=(
            f"This server allows Whisper {' or '.join(config.ALLOWED_WHISPER_MODELS)} only "
            "(larger models need more memory than it has)."))


# ---------------------------------------------------------------- queue admission

def admission(db, manager, kind: str, item_id: int, owner_id: Optional[int]) -> None:
    """Runs before a job joins the queue (JobManager.submit). Refusing marks
    the item failed with the reason and returns it to the user."""
    if not applies_to(owner_id):
        return
    from app.utils.job_manager import import_manager, job_manager, light_manager

    n = sum(m.waiting_count(owner_id, include_running=True) for m in (job_manager, import_manager, light_manager))
    if n >= config.MAX_QUEUED_JOBS:
        raise QueueRejected(429, (
            f"You already have {n} jobs waiting or running (the limit is {config.MAX_QUEUED_JOBS}). "
            "Wait for some to finish, then try again."))
    if kind in ("process", "export", "youtube_package", "url_import", "assistant_task"):
        check_storage(owner_id)
    if kind == "process":
        check_processing(db, owner_id, item_id)


def install() -> None:
    from app.utils.job_manager import import_manager, job_manager, light_manager
    for m in (job_manager, import_manager, light_manager):
        m.admission = admission
    job_manager.min_free_ram = config.MIN_FREE_RAM_MB * MB


# ---------------------------------------------------------------- usage summary

def usage(owner_id: int) -> dict:
    from app.utils.job_manager import import_manager, job_manager, light_manager

    jobs = []
    for m in (job_manager, import_manager, light_manager):
        jobs += m.owner_jobs(owner_id)
    limited = applies_to(owner_id)
    tomorrow = _today_start() + timedelta(days=1)
    return {
        "limits_enabled": limited,
        "storage_used": storage_used(owner_id, fresh=True),
        "storage_quota": storage_quota() if limited else None,
        "processing_minutes_today": round(processing_minutes_today(owner_id), 1),
        "processing_minutes_limit": config.DAILY_PROCESSING_MINUTES if limited else None,
        "resets_at": tomorrow.isoformat(),
        "jobs": jobs,
        "jobs_active": len(jobs),
        "max_queued_jobs": config.MAX_QUEUED_JOBS if limited else None,
        "max_upload_bytes": max_upload_bytes(owner_id),
        "max_video_minutes": config.MAX_VIDEO_MINUTES if limited else None,
        "whisper_models": config.ALLOWED_WHISPER_MODELS if enabled() else None,
        "heavy_workers": job_manager.slots,
    }


# ---------------------------------------------------------------- request rate limit

class RateLimiter:
    """Sliding one-minute window per key (account, or address if signed out)."""

    def __init__(self):
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float = 60.0) -> Optional[int]:
        """Record a request. Returns seconds to wait if over the limit, else None."""
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return max(1, math.ceil(window - (now - q[0])))
            q.append(now)
            if len(self._hits) > 10000:          # forget idle keys
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= window]:
                    self._hits.pop(k, None)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
_SAFE = ("GET", "HEAD", "OPTIONS")


async def rate_limit_middleware(request, call_next):
    path = request.url.path
    if not enabled() or not path.startswith("/api/") or path == "/api/health" or request.method == "OPTIONS":
        return await call_next(request)
    user = getattr(request.state, "user", None)
    key = f"u{user.id}" if user is not None else f"ip:{request.client.host if request.client else '?'}"
    wait = limiter.hit(key, config.RATE_LIMIT_PER_MIN)
    if wait is None and request.method not in _SAFE:
        wait = limiter.hit(key + ":w", config.RATE_LIMIT_WRITES_PER_MIN)
    if wait is not None:
        return JSONResponse(status_code=429, headers={"Retry-After": str(wait)},
                            content={"detail": f"Too many requests. Please wait {wait} s and try again."})
    return await call_next(request)
