"""Persistent, fair job queue for ClipPilot AI (Phase B).

Each manager is a "lane" of background work with a fixed number of worker
threads:

- heavy  (job_manager):    analysis, rendering, local AI, packages. One at a
                           time on this PC; on a server it follows CPU and RAM.
- import (import_manager): URL downloads (network-bound, low RAM), one at a time.
- light  (light_manager):  building .zip downloads (disk-bound), one at a time.

Every job is a row in the job_queue table, so:

- queued work survives a restart (server mode resumes it; desktop mode keeps
  the old behaviour and marks interrupted work failed);
- users take turns: the next job goes to whoever has the fewest jobs running
  and was served longest ago, so one person's 30 exports don't block everyone;
- a job that failed for a temporary reason (out of memory, network, a crash)
  is retried up to 2 more times, waiting 30 s, then 2 min;
- people waiting see their place in the queue and a time estimate in the
  job's own status message.

Runners keep their old signature fn(item_id, cancel_event) and still record
their own progress, success and failure on their item row (Export,
ProcessingJob...). The queue only reads that row to decide about retries.
"""

from __future__ import annotations

import gc
import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException

logger = logging.getLogger(__name__)

JobRunner = Callable[[int, threading.Event], None]

# Words in a failure message that mean "try again later", not "bad input"
TRANSIENT_HINTS = (
    "memoryerror", "out of memory", "cannot allocate", "not enough memory", "bad_alloc",
    "timed out", "timeout", "temporar", "try again", "connection", "network", "unreachable",
    "resource busy", "database is locked", "http error 5", " 502", " 503", " 504",
    "server restarted", "crashed",
)
RETRY_DELAYS = (30, 120)          # seconds before the 2nd and 3rd attempt
DEFAULT_SECONDS = {"process": 300, "export": 60, "youtube_package": 120, "metadata_ai": 60,
                   "assistant_task": 60, "url_import": 120, "zip": 20}
TERMINAL = ("completed", "failed", "cancelled")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _naive(dt: Optional[datetime]) -> Optional[datetime]:
    """SQLite hands datetimes back without a time zone; compare like with like."""
    return dt.replace(tzinfo=None) if dt is not None and dt.tzinfo else dt


def is_transient(message: Optional[str]) -> bool:
    if not message or not message.strip():
        return True                    # died without saying why (e.g. MemoryError())
    m = message.lower()
    return any(h in m for h in TRANSIENT_HINTS)


def fmt_wait(seconds: float) -> str:
    if seconds < 90:
        return "under 2 min"
    minutes = round(seconds / 60)
    return f"about {minutes} min" if minutes < 90 else f"about {minutes / 60:.1f} h"


class QueueRejected(HTTPException):
    """The job can't be queued (a limit was reached). Shown to the user."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(status_code=status_code, detail=detail)


@dataclass
class JobSpec:
    runner: JobRunner
    model: Any = None                     # ORM class of the item: .status / .message columns
    owner: Optional[Callable[[Any, int], Optional[int]]] = None   # (db, item_id) -> owner id
    retries: int = 2
    pending_status: str = "pending"
    sync: Optional[Callable[[Any, Any, str], None]] = None        # (db, item, new status): keep related rows in step


class JobManager:
    def __init__(self, name: str, lane: str, slots: int = 1):
        self._name = name
        self.lane = lane
        self.slots = max(1, int(slots))
        self._specs: Dict[str, JobSpec] = {}
        self._events: Dict[Tuple[str, int], threading.Event] = {}
        self._running: Dict[int, Tuple[str, int, Optional[int], float]] = {}   # row id -> (kind, item, owner, t0)
        self._last_served: Dict[Optional[int], int] = {}
        self._serve_counter = 0
        self._cv = threading.Condition()
        self._threads: List[threading.Thread] = []
        self._stopping = False
        self.admission: Optional[Callable[..., None]] = None    # set by app.services.quotas
        self.ram_guard = False                                   # heavy lane: check free RAM before a 2nd job
        self.min_free_ram = 1500 * 1024 ** 2

    # ------------------------------------------------------------ lifecycle

    def register(self, kind: str, runner: JobRunner, **spec) -> None:
        self._specs[kind] = JobSpec(runner=runner, **spec)

    def start(self) -> None:
        if any(t.is_alive() for t in self._threads):
            return
        self._stopping = False
        self._threads = [threading.Thread(target=self._worker, name=f"{self._name}-{i + 1}", daemon=True)
                         for i in range(self.slots)]
        for t in self._threads:
            t.start()
        logger.info(f"{self._name}: {self.slots} worker(s) started")

    def stop(self, timeout: float = 5.0) -> None:
        """Stop taking work. Running jobs are asked to stop; in server mode
        they're picked up again at the next start."""
        with self._cv:
            self._stopping = True
            for (kind, item), ev in self._events.items():
                if any(k == kind and i == item for k, i, _o, _t in self._running.values()):
                    ev.set()
            self._cv.notify_all()
        for t in self._threads:
            t.join(timeout)

    def recover(self, resume: bool) -> List[Tuple[str, int]]:
        """At startup, before start(): put back (resume=True) or close
        (resume=False) work left queued or running by the last run.
        Returns the (kind, item_id) pairs that will run again."""
        from app.database import QueuedJob, SessionLocal

        resumed = []
        db = SessionLocal()
        try:
            rows = (db.query(QueuedJob).filter(QueuedJob.lane == self.lane, QueuedJob.status.in_(["queued", "running"]))
                    .order_by(QueuedJob.id).all())
            for r in rows:
                spec = self._specs.get(r.kind)
                item = db.get(spec.model, r.item_id) if spec and spec.model else None
                if spec is None or (spec.model is not None and item is None):
                    r.status, r.finished_at, r.last_error = "cancelled", utcnow(), "Item no longer exists"
                    continue
                if item is not None and item.status in TERMINAL:
                    r.status, r.finished_at = ("done" if item.status == "completed" else item.status), utcnow()
                    continue
                was_running = r.status == "running"
                if resume and (not was_running or r.attempts < r.max_attempts):
                    r.status, r.run_after = "queued", None
                    if was_running:
                        r.last_error = "Interrupted by a server restart"
                    if item is not None:
                        self._set_item(db, spec, item, spec.pending_status,
                                       "Resuming after a server restart" if was_running else "Waiting in queue")
                    self._events[(r.kind, r.item_id)] = threading.Event()
                    resumed.append((r.kind, r.item_id))
                else:
                    r.status, r.finished_at = "failed", utcnow()
                    r.last_error = "Interrupted by a server restart"
            # Old bookkeeping rows (the user's own items are never touched here)
            cutoff = utcnow() - timedelta(days=14)
            db.query(QueuedJob).filter(QueuedJob.lane == self.lane, QueuedJob.status.in_(["done", "failed", "cancelled"]),
                                       QueuedJob.finished_at < cutoff).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()
        if resumed:
            logger.info(f"{self._name}: resuming {len(resumed)} job(s) after restart")
        return resumed

    # ------------------------------------------------------------ public API

    def submit(self, kind: str, item_id: int, owner_id: Optional[int] = None) -> None:
        if kind not in self._specs:
            raise ValueError(f"Unknown job kind: {kind}")
        from app.database import QueuedJob, SessionLocal

        spec = self._specs[kind]
        db = SessionLocal()
        try:
            if owner_id is None and spec.owner is not None:
                owner_id = spec.owner(db, item_id)
            if self.admission is not None:
                try:
                    self.admission(db, self, kind, item_id, owner_id)
                except QueueRejected as e:
                    db.rollback()
                    item = db.get(spec.model, item_id) if spec.model else None
                    if item is not None:
                        self._set_item(db, spec, item, "failed", str(e.detail))
                        db.commit()
                    raise
            db.add(QueuedJob(lane=self.lane, kind=kind, item_id=item_id, owner_id=owner_id,
                             status="queued", max_attempts=1 + max(0, spec.retries)))
            db.commit()
        finally:
            db.close()
        with self._cv:
            self._events[(kind, item_id)] = threading.Event()
            self._cv.notify_all()
        logger.info(f"Queued {kind} job {item_id} ({self.lane} lane)")
        self.refresh_messages()

    def cancel(self, kind: str, item_id: int) -> bool:
        """Signal a queued or running job to stop. Returns False if unknown.
        A queued job still starts, sees the signal and marks itself cancelled."""
        with self._cv:
            ev = self._events.get((kind, item_id))
        if ev is None:
            return False
        ev.set()
        return True

    def is_busy(self) -> bool:
        if self._running:
            return True
        return self.waiting_count() > 0

    def waiting_count(self, owner_id: Optional[int] = None, include_running: bool = False) -> int:
        from app.database import QueuedJob, SessionLocal

        states = ["queued", "running"] if include_running else ["queued"]
        with SessionLocal() as db:
            q = db.query(QueuedJob).filter(QueuedJob.lane == self.lane, QueuedJob.status.in_(states))
            if owner_id is not None:
                q = q.filter(QueuedJob.owner_id == owner_id)
            return q.count()

    def owner_jobs(self, owner_id: Optional[int]) -> List[dict]:
        """One user's running and waiting jobs, with place in line and an
        estimate. Other users' jobs only show up as a count ahead."""
        out = []
        for row in self._plan():
            if row["owner_id"] == owner_id:
                out.append({k: row[k] for k in ("kind", "item_id", "state", "position", "eta_seconds")})
        return out

    # ------------------------------------------------------------ scheduling

    def _pick_key(self, served: Dict[Optional[int], int], running: Counter):
        return lambda r: (running[r.owner_id], served.get(r.owner_id, 0), r.id)

    def _claim(self):
        """Take the next job, fairly between owners. Call with self._cv held."""
        from app.database import QueuedJob, SessionLocal
        from sqlalchemy import or_

        if len(self._running) >= self.slots:
            return None
        if self.ram_guard and self._running:
            from app.utils.system import available_ram_bytes
            free = available_ram_bytes()
            if free is not None and free < self.min_free_ram:
                return None
        db = SessionLocal()
        try:
            now = utcnow()
            rows = (db.query(QueuedJob).filter(QueuedJob.lane == self.lane, QueuedJob.status == "queued",
                                               or_(QueuedJob.run_after.is_(None), QueuedJob.run_after <= now))
                    .all())
            if not rows:
                return None
            running = Counter(o for _k, _i, o, _t in self._running.values())
            pick = min(rows, key=self._pick_key(self._last_served, running))
            pick.status, pick.started_at, pick.attempts = "running", now, pick.attempts + 1
            db.commit()
            self._serve_counter += 1
            self._last_served[pick.owner_id] = self._serve_counter
            self._running[pick.id] = (pick.kind, pick.item_id, pick.owner_id, time.monotonic())
            return pick.id, pick.kind, pick.item_id, pick.attempts, pick.max_attempts
        finally:
            db.close()

    def _worker(self) -> None:
        while True:
            with self._cv:
                job = None
                while not self._stopping:
                    job = self._claim()
                    if job is not None:
                        break
                    self._cv.wait(timeout=5.0)
                if self._stopping and job is None:
                    return
            self.refresh_messages()
            self._run(*job)
            with self._cv:
                self._cv.notify_all()
            self.refresh_messages()

    def _run(self, row_id: int, kind: str, item_id: int, attempt: int, max_attempts: int) -> None:
        from app.database import QueuedJob, SessionLocal

        spec = self._specs.get(kind)
        with self._cv:
            cancel = self._events.setdefault((kind, item_id), threading.Event())
        crash = None
        try:
            logger.info(f"Running {kind} job {item_id} (attempt {attempt} of {max_attempts})")
            if spec is None:
                raise RuntimeError(f"Unknown job kind: {kind}")
            from app.settings_store import set_settings_owner
            owner = self._running.get(row_id, (None, None, None, None))[2]
            set_settings_owner(owner)        # the job uses its owner's preferences (server mode)
            spec.runner(item_id, cancel)
        except Exception as e:   # runners record their own failures; this is a safety net
            logger.exception(f"Unhandled error in {kind} job {item_id}")
            crash = f"crashed: {type(e).__name__}: {e}"
        finally:
            gc.collect()   # release Whisper buffers / numpy arrays between jobs

        db = SessionLocal()
        try:
            row = db.get(QueuedJob, row_id)
            item = db.get(spec.model, item_id) if spec and spec.model else None
            state, error = "done", None
            if crash is not None:
                state, error = "failed", crash
            elif item is not None and item.status == "failed":
                state, error = "failed", item.message
            elif item is not None and item.status == "cancelled":
                state = "cancelled"
            stopping = self._stopping
            retry = (state == "failed" and not cancel.is_set() and spec is not None and spec.model is not None
                     and attempt < max_attempts and is_transient(error) and not stopping)
            if retry:
                delay = RETRY_DELAYS[min(attempt - 1, len(RETRY_DELAYS) - 1)]
                row.status, row.run_after, row.last_error = "queued", utcnow() + timedelta(seconds=delay), (error or "")[:1000]
                if item is not None:
                    reason = (error or "an unexpected error").replace("crashed: ", "")[:200]
                    self._set_item(db, spec, item, spec.pending_status,
                                   f"Retrying in {delay} s (attempt {attempt + 1} of {max_attempts}) after a temporary problem: {reason}")
                logger.warning(f"{kind} job {item_id} failed ({error}); retry {attempt + 1}/{max_attempts} in {delay}s")
            elif stopping and (crash is not None or cancel.is_set()) and item is not None and item.status not in TERMINAL:
                row.status = "running"     # shutting down: recover() decides at the next start
            else:
                row.status, row.finished_at, row.last_error = state, utcnow(), (error or None) and error[:1000]
                if crash is not None and item is not None and item.status not in TERMINAL:
                    self._set_item(db, spec, item, "failed", "Something went wrong while running this job. Try again.")
            db.commit()
        finally:
            db.close()
            with self._cv:
                self._running.pop(row_id, None)
                if not self._stopping:
                    still_queued = retry if 'retry' in locals() else False
                    if not still_queued:
                        self._events.pop((kind, item_id), None)

    # ------------------------------------------------------------ waiting messages

    def _durations(self, db) -> Dict[str, float]:
        """Average run time per kind from recent finished jobs."""
        from app.database import QueuedJob

        rows = (db.query(QueuedJob.kind, QueuedJob.started_at, QueuedJob.finished_at)
                .filter(QueuedJob.lane == self.lane, QueuedJob.status == "done", QueuedJob.started_at.isnot(None),
                        QueuedJob.finished_at.isnot(None))
                .order_by(QueuedJob.id.desc()).limit(200).all())
        acc: Dict[str, List[float]] = {}
        for kind, s, f in rows:
            if len(acc.setdefault(kind, [])) < 20:
                acc[kind].append(max(1.0, (_naive(f) - _naive(s)).total_seconds()))
        return {k: sum(v) / len(v) for k, v in acc.items() if v}

    def _plan(self) -> List[dict]:
        """Running jobs plus waiting jobs in the order they'll probably run."""
        from app.database import QueuedJob, SessionLocal

        with SessionLocal() as db:
            avg = self._durations(db)
            waiting = (db.query(QueuedJob).filter(QueuedJob.lane == self.lane, QueuedJob.status == "queued")
                       .order_by(QueuedJob.id).all())
            run_rows = (db.query(QueuedJob).filter(QueuedJob.lane == self.lane, QueuedJob.status == "running").all())
        est = lambda kind: avg.get(kind, DEFAULT_SECONDS.get(kind, 60))
        now = utcnow().replace(tzinfo=None)
        plan, busy = [], []
        for r in run_rows:
            left = est(r.kind) - ((now - _naive(r.started_at)).total_seconds() if r.started_at else 0)
            busy.append(max(10.0, left))
            plan.append({"row_id": r.id, "kind": r.kind, "item_id": r.item_id, "owner_id": r.owner_id,
                         "state": "running", "position": 0, "eta_seconds": 0, "run_after": None})
        served = dict(self._last_served)
        counter = self._serve_counter
        free_at = sorted(busy + [0.0] * max(0, self.slots - len(busy)))[: self.slots] or [0.0]
        pending = list(waiting)
        position = 0
        while pending:
            pick = min(pending, key=lambda r: (served.get(r.owner_id, 0), r.id))
            pending.remove(pick)
            counter += 1
            served[pick.owner_id] = counter
            position += 1
            start = min(free_at)
            free_at[free_at.index(start)] = start + est(pick.kind)
            plan.append({"row_id": pick.id, "kind": pick.kind, "item_id": pick.item_id, "owner_id": pick.owner_id,
                         "state": "waiting", "position": position, "eta_seconds": round(start),
                         "run_after": pick.run_after})
        return plan

    def refresh_messages(self) -> None:
        """Write "place in queue + estimate" into each waiting item's message."""
        try:
            plan = [p for p in self._plan() if p["state"] == "waiting"]
        except Exception:
            logger.exception("Could not work out queue positions")
            return
        if not plan:
            return
        from app.database import SessionLocal

        now = utcnow().replace(tzinfo=None)
        db = SessionLocal()
        try:
            changed = False
            for p in plan:
                spec = self._specs.get(p["kind"])
                if spec is None or spec.model is None:
                    continue
                if p["run_after"] is not None and _naive(p["run_after"]) > now:
                    continue                          # keeps its "Retrying in ..." message
                item = db.get(spec.model, p["item_id"])
                if item is None or item.status != spec.pending_status:
                    continue
                ahead = p["position"] - 1
                if ahead == 0 and p["eta_seconds"] < 5:
                    msg = "Starting next"
                elif ahead == 0:
                    msg = f"Next in queue, {fmt_wait(p['eta_seconds'])}"
                else:
                    msg = f"Waiting in queue: {ahead} job{'s' if ahead != 1 else ''} ahead, {fmt_wait(p['eta_seconds'])}"
                if (item.message or "").startswith("Resuming after a server restart"):
                    msg = f"Resuming after a server restart. {msg}"
                if item.message != msg:
                    # Conditional UPDATE: the worker may have claimed this item
                    # since it was read; never overwrite a running job's
                    # progress message ("Downloading ...") with "Starting next".
                    model = spec.model
                    db.query(model).filter(model.id == item.id, model.status == spec.pending_status) \
                        .update({model.message: msg}, synchronize_session=False)
                    changed = True
            if changed:
                db.commit()
        except Exception:
            db.rollback()
            logger.exception("Could not update queue messages")
        finally:
            db.close()

    # ------------------------------------------------------------ item rows

    @staticmethod
    def _set_item(db, spec: JobSpec, item, status: str, message: str) -> None:
        item.status = status
        item.message = message[:1000]
        if hasattr(item, "completed_at"):
            item.completed_at = utcnow() if status in TERMINAL else None
        if status == spec.pending_status and hasattr(item, "progress"):
            item.progress = 0
        if spec.sync is not None:
            spec.sync(db, item, status)


def _heavy_slots() -> int:
    from app import config
    if not config.AUTH_ENABLED:
        return 1                         # desktop: one heavy job at a time, as before
    if config.HEAVY_JOBS > 0:
        return config.HEAVY_JOBS
    from app.utils.system import auto_heavy_slots
    return auto_heavy_slots()


# Process-wide instances used by the API routers
job_manager = JobManager("clippilot-worker", lane="heavy", slots=_heavy_slots())
job_manager.ram_guard = True
# URL downloads: network-bound and low on RAM, so they never hold up analysis
# or exports - and only one download at a time.
import_manager = JobManager("clippilot-import", lane="import")
# .zip downloads built in the background (server mode)
light_manager = JobManager("clippilot-light", lane="light")


def _publish_slots() -> int:
    from app import config
    return config.YOUTUBE_MAX_UPLOADS


# YouTube uploads (network-bound): limited so uploads don't saturate the
# server's bandwidth or Google's per-minute limits; never block analysis.
publish_manager = JobManager("clippilot-publish", lane="publish", slots=_publish_slots())
