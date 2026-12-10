"""CPU and memory facts for deciding how much work to run at once.
Standard library only (no psutil): Windows API through ctypes, /proc on Linux."""

from __future__ import annotations

import ctypes
import os
import sys
from typing import Optional


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _memory() -> tuple[Optional[int], Optional[int]]:
    """(total, available) physical memory in bytes, or None if unknown."""
    try:
        if sys.platform == "win32":
            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullTotalPhys), int(st.ullAvailPhys)
            return None, None
        info = {}
        with open("/proc/meminfo", encoding="ascii") as f:
            for line in f:
                key, _, rest = line.partition(":")
                info[key] = int(rest.split()[0]) * 1024
        return info.get("MemTotal"), info.get("MemAvailable")
    except Exception:
        return None, None


def total_ram_bytes() -> Optional[int]:
    return _memory()[0]


def available_ram_bytes() -> Optional[int]:
    return _memory()[1]


def cpu_count() -> int:
    try:
        return len(os.sched_getaffinity(0))   # respects container/VM limits on Linux
    except AttributeError:
        return os.cpu_count() or 1


def auto_heavy_slots() -> int:
    """Heavy jobs to run at once: one per 2 cores and per 4 GB beyond the
    first 2 GB, at least one. Oracle's free A1 VM (2 cores, 12 GB) -> 1."""
    total = total_ram_bytes() or 8 * 1024 ** 3
    by_ram = int((total / 1024 ** 3 - 2) // 4)
    return max(1, min(cpu_count() // 2, by_ram))
