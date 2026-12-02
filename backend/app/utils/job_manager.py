"""Lightweight sequential job manager for ClipPilot AI.

Suitable for 8 GB RAM computers - processes one video job at a time
with proper resource cleanup between jobs.
"""

import gc
import logging
import os
import signal
import threading
from collections import OrderedDict
from typing import Optional, OrderedDict as OrderedDictType

from app.database import get_db, ProcessingJob, Project

logger = logging.getLogger(__name__)


class JobManager:
    """Manages processing jobs sequentially to avoid memory overflow."""

    def __init__(self, max_concurrent: int = 1, memory_limit_mb: int = 512):
        self.max_concurrent = max_concurrent
        self.memory_limit_mb = memory_limit_mb
        
        # Track active jobs (ordered by submission time)
        self._active_jobs: OrderedDictType[int, dict] = OrderedDict()
        self._lock = threading.Lock()
        
        # Event to signal job cancellation
        self._cancel_events: dict[int, threading.Event] = {}
    
    def submit_job(
        self,
        job_id: int,
        project_id: int,
        job_type: str,
    ) -> bool:
        """Submit a job for processing."""
        with self._lock:
            if len(self._active_jobs) >= self.max_concurrent:
                logger.warning(
                    f"Cannot submit job {job_id}: maximum concurrent jobs "
                    f"({self.max_concurrent}) reached"
                )
                return False
            
            if job_id in self._active_jobs:
                logger.warning(f"Job {job_id} already active")
                return False
            
            self._active_jobs[job_id] = {
                "project_id": project_id,
                "job_type": job_type,
                "status": "pending",
                "progress": 0,
                "message": "",
                "created_at": None,
                "started_at": None,
                "completed_at": None,
            }
            
            # Create cancel event
            self._cancel_events[job_id] = threading.Event()
            
            logger.info(f"Job {job_id} submitted: {job_type}")
            return True
    
    def cancel_job(self, job_id: int) -> bool:
        """Cancel a running job."""
        with self._lock:
            if job_id not in self._active_jobs:
                logger.warning(f"Job {job_id} not found")
                return False
            
            self._active_jobs[job_id]["status"] = "cancelled"
            self._cancel_events[job_id].set()
            
            logger.info(f"Job {job_id} cancelled")
            return True
    
    def get_next_job(self) -> Optional[dict]:
        """Get the next pending job in sequence."""
        with self._lock:
            for job_id, job_info in self._active_jobs.items():
                if job_info["status"] == "pending":
                    return {"job_id": job_id, "info": job_info}
            return None
    
    def start_job(self, job_id: int) -> None:
        """Mark a job as started."""
        with self._lock:
            if job_id in self._active_jobs:
                self._active_jobs[job_id]["status"] = "running"
                self._active_jobs[job_id]["started_at"] = (
                    __import__("datetime").datetime.now()
                )
                logger.info(f"Job {job_id} started")
    
    def complete_job(self, job_id: int) -> None:
        """Mark a job as completed and clean up."""
        with self._lock:
            if job_id in self._active_jobs:
                self._active_jobs[job_id]["status"] = "completed"
                self._active_jobs[job_id]["completed_at"] = (
                    __import__("datetime").datetime.now()
                )
                
                # Remove from active jobs
                self._active_jobs.pop(job_id, None)
                
                # Remove cancel event
                self._cancel_events.pop(job_id, None)
                
                # Force garbage collection
                gc.collect()
                
                logger.info(f"Job {job_id} completed and cleaned up")
    
    def fail_job(self, job_id: int, error_message: str) -> None:
        """Mark a job as failed."""
        with self._lock:
            if job_id in self._active_jobs:
                self._active_jobs[job_id]["status"] = "failed"
                self._active_jobs[job_id]["message"] = error_message
                self._active_jobs[job_id]["completed_at"] = (
                    __import__("datetime").datetime.now()
                )
                
                # Remove from active jobs
                self._active_jobs.pop(job_id, None)
                
                # Remove cancel event
                self._cancel_events.pop(job_id, None)
                
                # Force garbage collection
                gc.collect()
                
                logger.error(f"Job {job_id} failed: {error_message}")
    
    def is_cancelled(self, job_id: int) -> bool:
        """Check if a job has been cancelled."""
        return (
            job_id in self._active_jobs
            and self._cancel_events.get(job_id, None)
            and self._cancel_events[job_id].is_set()
        )
    
    def get_active_job_count(self) -> int:
        """Get the number of active jobs."""
        with self._lock:
            return len(self._active_jobs)
    
    def cleanup_completed(self) -> None:
        """Clean up any completed/failed jobs that are stuck."""
        with self._lock:
            completed_ids = [
                job_id for job_id, info in self._active_jobs.items()
                if info["status"] in ["completed", "failed", "cancelled"]
            ]
            
            for job_id in completed_ids:
                self._active_jobs.pop(job_id, None)
                self._cancel_events.pop(job_id, None)
            
            if completed_ids:
                logger.info(f"Cleaned up {len(completed_ids)} completed jobs")
                gc.collect()