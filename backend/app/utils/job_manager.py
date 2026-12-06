"""Lightweight sequential job manager for ClipPilot AI.

Suitable for 8 GB RAM computers: a single background worker thread runs
one job at a time (transcription or export), so two heavy jobs never
compete for memory. Job state lives in the database, so the API can
report progress while the worker runs, and the API event loop is never
blocked by FFmpeg or Whisper.
"""

import gc
import logging
import queue
import threading
from datetime import datetime, timezone
from typing import Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Job kinds and the functions that run them are registered by the
# pipeline module: kind -> fn(item_id, cancel_event)
JobRunner = Callable[[int, threading.Event], None]


class JobManager:
    """Single-worker FIFO job queue."""

    def __init__(self, name: str = "clippilot-worker"):
        self._name = name
        self._queue: "queue.Queue[Optional[Tuple[str, int]]]" = queue.Queue()
        self._runners: Dict[str, JobRunner] = {}
        self._cancel_events: Dict[Tuple[str, int], threading.Event] = {}
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._current: Optional[Tuple[str, int]] = None

    # ---------- lifecycle ----------

    def register(self, kind: str, runner: JobRunner) -> None:
        self._runners[kind] = runner

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._worker, name=self._name, daemon=True)
        self._thread.start()
        logger.info("Job worker started")

    def stop(self, timeout: float = 5.0) -> None:
        """Ask the worker to finish after the current job (used on shutdown)."""
        with self._lock:
            for ev in self._cancel_events.values():
                ev.set()
        self._queue.put(None)
        if self._thread:
            self._thread.join(timeout)

    # ---------- public API ----------

    def submit(self, kind: str, item_id: int) -> None:
        if kind not in self._runners:
            raise ValueError(f"Unknown job kind: {kind}")
        with self._lock:
            self._cancel_events[(kind, item_id)] = threading.Event()
        self._queue.put((kind, item_id))
        logger.info(f"Queued {kind} job {item_id} (queue size {self._queue.qsize()})")

    def cancel(self, kind: str, item_id: int) -> bool:
        """Signal a queued or running job to stop. Returns False if unknown."""
        with self._lock:
            ev = self._cancel_events.get((kind, item_id))
        if ev is None:
            return False
        ev.set()
        return True

    def is_busy(self) -> bool:
        return self._current is not None or not self._queue.empty()

    # ---------- worker ----------

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                break
            kind, item_id = item
            with self._lock:
                cancel = self._cancel_events.get(item)
            if cancel is None:
                continue
            self._current = item
            try:
                logger.info(f"Running {kind} job {item_id}")
                self._runners[kind](item_id, cancel)
            except Exception:  # runners record their own failures; this is a safety net
                logger.exception(f"Unhandled error in {kind} job {item_id}")
            finally:
                self._current = None
                with self._lock:
                    self._cancel_events.pop(item, None)
                gc.collect()  # release Whisper buffers/numpy arrays between jobs


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# Process-wide instance used by the API routers
job_manager = JobManager()
# Separate single worker for URL downloads (network-bound, low RAM), so a long
# download never holds up analysis or exports - and only one download at a time.
import_manager = JobManager("clippilot-import")
