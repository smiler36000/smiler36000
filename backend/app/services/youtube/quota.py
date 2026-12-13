"""YouTube Data API quota bookkeeping (per Google Cloud project, per Pacific day).

Google's documented defaults (determine_quota_cost, checked Dec 2026):
  * videos.insert: its own bucket, 1 per call, 100 uploads per day;
  * everything else: 10,000 units per day (thumbnails.set 50, channels.list 1,
    videos.list 1);
  * both reset at midnight Pacific Time.

ClipPilot counts what it spends, refuses work it can't afford before
calling Google, and marks the day exhausted when Google answers
quotaExceeded / uploadLimitExceeded (Google's count wins: other apps may
share the project). Python on Windows has no time-zone database without the
tzdata package, so Pacific time is worked out from the US DST rule.
"""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone
from typing import Optional

COSTS = {"thumbnails.set": 50, "channels.list": 1, "videos.list": 1}
_lock = threading.Lock()


class QuotaExhausted(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind          # "uploads" | "units"


def _nth_sunday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def pacific_now(now: Optional[datetime] = None) -> datetime:
    """Current time in America/Los_Angeles (PST UTC-8, PDT UTC-7 from the
    2nd Sunday of March 02:00 local to the 1st Sunday of November 02:00)."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    utc = now.astimezone(timezone.utc).replace(tzinfo=None)
    y = utc.year
    dst_start = datetime.combine(_nth_sunday(y, 3, 2), datetime.min.time()) + timedelta(hours=10)   # 02:00 PST = 10:00 UTC
    dst_end = datetime.combine(_nth_sunday(y, 11, 1), datetime.min.time()) + timedelta(hours=9)     # 02:00 PDT = 09:00 UTC
    offset = -7 if dst_start <= utc < dst_end else -8
    return utc + timedelta(hours=offset)


def pacific_day(now: Optional[datetime] = None) -> str:
    return pacific_now(now).strftime("%Y-%m-%d")


def resets_at(now: Optional[datetime] = None) -> datetime:
    """Next Pacific midnight, in UTC."""
    now = now or datetime.now(timezone.utc)
    p = pacific_now(now)
    next_midnight = datetime.combine(p.date() + timedelta(days=1), datetime.min.time())
    for off in (7, 8):                     # PDT or PST, whichever maps back to that midnight
        utc = (next_midnight + timedelta(hours=off)).replace(tzinfo=timezone.utc)
        if pacific_now(utc) == next_midnight:
            return utc
    return (next_midnight + timedelta(hours=8)).replace(tzinfo=timezone.utc)


def _row(db, day: str):
    from app.database import YouTubeQuota
    row = db.get(YouTubeQuota, day)
    if row is None:
        row = YouTubeQuota(day=day, units_used=0, uploads_used=0, units_exhausted=False, uploads_exhausted=False)
        db.add(row)
        db.flush()
    return row


def _limits():
    from app import config
    return config.YOUTUBE_DAILY_UPLOADS, config.YOUTUBE_DAILY_UNITS


def _reset_text() -> str:
    return "Google's daily YouTube quota resets at midnight Pacific Time."


def reserve_upload(db) -> None:
    """Count one videos.insert before starting it (commits)."""
    max_uploads, _ = _limits()
    with _lock:
        row = _row(db, pacific_day())
        if row.uploads_exhausted or row.uploads_used >= max_uploads:
            db.commit()
            raise QuotaExhausted("uploads", f"The daily YouTube upload limit for this app has been reached "
                                            f"({max_uploads} uploads). {_reset_text()}")
        row.uploads_used += 1
        db.commit()


def reserve_units(db, method: str) -> None:
    _, max_units = _limits()
    cost = COSTS.get(method, 1)
    with _lock:
        row = _row(db, pacific_day())
        if row.units_exhausted or row.units_used + cost > max_units:
            db.commit()
            raise QuotaExhausted("units", f"The daily YouTube API quota for this app is used up "
                                          f"({row.units_used} of {max_units} units). {_reset_text()}")
        row.units_used += cost
        db.commit()


def mark_exhausted(db, kind: str) -> None:
    with _lock:
        row = _row(db, pacific_day())
        if kind == "uploads":
            row.uploads_exhausted = True
        else:
            row.units_exhausted = True
        db.commit()


def summary(db) -> dict:
    from app.database import YouTubeQuota
    max_uploads, max_units = _limits()
    day = pacific_day()
    row = db.query(YouTubeQuota).filter(YouTubeQuota.day == day).execution_options(all_owners=True).first()
    used_u = row.uploads_used if row else 0
    used_n = row.units_used if row else 0
    return {
        "day": day,
        "uploads_used": used_u, "uploads_limit": max_uploads,
        "uploads_left": 0 if row and row.uploads_exhausted else max(0, max_uploads - used_u),
        "units_used": used_n, "units_limit": max_units,
        "units_left": 0 if row and row.units_exhausted else max(0, max_units - used_n),
        "resets_at": resets_at().isoformat(),
        "note": "Counted by ClipPilot for this server's Google Cloud project; Google's own count is final.",
    }
