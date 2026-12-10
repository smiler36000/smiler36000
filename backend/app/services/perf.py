"""Processing modes and honest performance measurement.

Modes (Settings.processing_mode, or per request):
  fast      quickest previews: Whisper beam 1, 720p "low" renders, no
            loudness pass, centre crop unless framing was chosen explicitly
  balanced  the previous defaults (beam 2, 1080p "medium", loudness on)
  high      best output: Whisper beam 5, 1080p "high" encoder quality

The Whisper *model* is the one chosen in Settings (only models installed on
D: are used; nothing is downloaded by switching modes).

ResourceSampler measures, while a job runs: wall time per stage, the peak
working-set memory of this backend process (Windows API; FFmpeg child
processes are separate and not included) and the peak size of ClipPilot's
temp folders on D:.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterable, Optional

PROCESSING_MODES: Dict[str, Dict] = {
    "fast": {"label": "Fast", "beam_size": 1, "export_quality": "low", "export_resolution": "720",
             "normalize_audio": False, "default_reframe": "center",
             "note": "Quick previews: 720p, lighter encoding, no loudness pass, centre crop unless you pick framing."},
    "balanced": {"label": "Balanced", "beam_size": 2, "export_quality": "medium", "export_resolution": "1080",
                 "normalize_audio": True, "default_reframe": None,
                 "note": "The previous defaults: 1080p, medium quality, loudness levelled."},
    "high": {"label": "High quality", "beam_size": 5, "export_quality": "high", "export_resolution": "1080",
             "normalize_audio": True, "default_reframe": None,
             "note": "Best output: more careful transcription (beam 5) and higher encoder quality. Slower."},
}


def mode(name: Optional[str]) -> Dict:
    return PROCESSING_MODES.get(name or "balanced", PROCESSING_MODES["balanced"])


# ---------------------------------------------------------------- memory

class _PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def process_memory_bytes() -> Optional[int]:
    """Current working set (Windows) / resident memory (Linux) of this
    process, or None if unavailable."""
    if sys.platform != "win32":
        try:
            with open("/proc/self/status", encoding="ascii") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        return None
    try:
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(_PMC)
        k32 = ctypes.windll.kernel32
        # 64-bit handles: declare the types, or the pseudo-handle -1 gets truncated
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        fn = ctypes.windll.psapi.GetProcessMemoryInfo
        fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PMC), ctypes.c_ulong]
        fn.restype = ctypes.c_int
        if fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
            return int(pmc.WorkingSetSize)
    except (AttributeError, OSError):
        pass
    return None


def folder_bytes(folders: Iterable[Path]) -> int:
    total = 0
    for d in folders:
        try:
            for entry in os.scandir(d):
                if entry.is_file(follow_symlinks=False):
                    try:
                        total += entry.stat().st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total


class ResourceSampler:
    """Samples memory and temp-folder size in a background thread; times stages."""

    def __init__(self, temp_folders: Iterable[Path], interval: float = 1.0):
        self.temp_folders = list(temp_folders)
        self.interval = interval
        self.peak_mem = process_memory_bytes() or 0
        self.start_mem = self.peak_mem
        self.peak_temp = folder_bytes(self.temp_folders)
        self.stages: Dict[str, float] = {}
        self._t0 = time.perf_counter()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="resource-sampler", daemon=True)

    def _run(self):
        while not self._stop.wait(self.interval):
            m = process_memory_bytes()
            if m:
                self.peak_mem = max(self.peak_mem, m)
            self.peak_temp = max(self.peak_temp, folder_bytes(self.temp_folders))

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=2)

    @contextmanager
    def stage(self, name: str):
        t = time.perf_counter()
        try:
            yield
        finally:
            self.stages[name] = round(self.stages.get(name, 0.0) + time.perf_counter() - t, 2)

    def summary(self) -> Dict:
        return {
            "stages": dict(self.stages),
            "total_seconds": round(time.perf_counter() - self._t0, 2),
            "peak_memory_mb": round(self.peak_mem / 2**20) if self.peak_mem else None,
            "start_memory_mb": round(self.start_mem / 2**20) if self.start_mem else None,
            "peak_temp_mb": round(self.peak_temp / 2**20, 1),
            "memory_note": "Backend process only; FFmpeg runs as a separate process.",
        }
