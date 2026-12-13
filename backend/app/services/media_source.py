"""Where the pixels for a time range live.

"full" videos (uploads, short YouTube videos) have the whole file at
``Video.storage_path``.  "audio_first" videos keep only the audio stream
there; picture exists as ``VideoSegment`` files fetched for the clips.
Every FFmpeg operation (preview, thumbnails, reframing, export) asks
:func:`resolve` for a file and a *local* start time instead of reading
``storage_path`` directly.

Sections are fetched on demand when a range isn't covered yet (for example
after the user extends a trim), one fetch per video at a time.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Tuple

from app.config import SEGMENT_MERGE_GAP, SEGMENT_PAD, WORKING_DIR

logger = logging.getLogger(__name__)

_locks: dict = {}
_locks_guard = threading.Lock()


class MediaUnavailable(RuntimeError):
    """The picture for this range isn't stored and couldn't be fetched."""


@dataclass
class Source:
    path: str
    offset: float          # source time of the file's zero
    start: float           # usable range in source times
    end: float
    mode: str              # full | audio_first

    def local(self, t: float) -> float:
        return max(0.0, t - self.offset)


def is_audio_first(video) -> bool:
    return (getattr(video, "media_mode", None) or "full") == "audio_first"


def video_dir(video_id: int):
    return WORKING_DIR / f"video_{video_id}"


def _lock(video_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(video_id, threading.Lock())


def covering(db, video, start: float, end: float):
    from app.database import VideoSegment
    return (db.query(VideoSegment)
            .filter(VideoSegment.video_id == video.id, VideoSegment.start <= start + 0.05,
                    VideoSegment.end >= end - 0.05)
            .order_by(VideoSegment.end - VideoSegment.start)
            .first())


def merge_ranges(ranges: Iterable[Tuple[float, float]], duration: float,
                 pad: float = SEGMENT_PAD, gap: float = SEGMENT_MERGE_GAP) -> List[Tuple[float, float]]:
    """Pad each clip range and merge neighbours, so close clips share one fetch."""
    padded = sorted((max(0.0, a - pad), min(duration or b + pad, b + pad)) for a, b in ranges if b > a)
    out: List[List[float]] = []
    for a, b in padded:
        if out and a - out[-1][1] <= gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def fetch_ranges(db, video, ranges: List[Tuple[float, float]], on_progress: Callable[[int, int], None] = None,
                 is_cancelled: Callable[[], bool] = lambda: False) -> int:
    """Fetch every range not yet covered.  Returns the number fetched."""
    from app.database import VideoSegment
    from app.services.sources import youtube_download as yd

    if not is_audio_first(video):
        return 0
    if not video.source_url:
        raise MediaUnavailable("This video has no source link to fetch clip sections from.")
    with _lock(video.id):
        todo = [(a, b) for a, b in ranges if covering(db, video, a, b) is None]
        if not todo:
            return 0
        streams = yd.section_streams(video.source_url)      # one lookup per batch
        out_dir = video_dir(video.id)
        out_dir.mkdir(parents=True, exist_ok=True)
        for n, (a, b) in enumerate(todo):
            if on_progress:
                on_progress(n, len(todo))
            path = str(out_dir / f"section_{int(a)}_{int(b)}_{uuid.uuid4().hex[:6]}.mp4")
            try:
                r = yd.fetch_section(streams, a, b, path, is_cancelled)
            except yd.YouTubeRetrievalError:
                yd.forget_streams(video.source_url)     # the next attempt looks up fresh links
                raise
            db.add(VideoSegment(video_id=video.id, offset=r["offset"], start=r["start"], end=r["end"],
                                path=r["path"], height=streams.get("height"), file_size=r["bytes"]))
            db.commit()
            logger.info(f"Video {video.id}: fetched section {r['start']:.1f}-{r['end']:.1f}s "
                        f"({r['bytes'] / 1024 ** 2:.1f} MB)")
        if on_progress:
            on_progress(len(todo), len(todo))
        return len(todo)


def resolve(db, video, start: float, end: float, fetch: bool = True,
            pad: float = SEGMENT_PAD) -> Source:
    """File + offset holding picture and sound for [start, end]."""
    if not is_audio_first(video):
        if not video.storage_path or not os.path.isfile(video.storage_path):
            raise MediaUnavailable("The video file is missing.")
        return Source(video.storage_path, 0.0, 0.0, video.duration or end, "full")
    start, end = max(0.0, start), min(video.duration or end, end)
    seg = covering(db, video, start, end)
    if seg is None and fetch:
        from app.services.sources import youtube_download as yd
        try:
            fetch_ranges(db, video, merge_ranges([(start, end)], video.duration, pad=pad))
        except yd.YouTubeRetrievalError as e:
            raise MediaUnavailable(str(e))
        seg = covering(db, video, start, end)
    if seg is None or not os.path.isfile(seg.path):
        raise MediaUnavailable("This part of the video hasn't been fetched yet.")
    return Source(seg.path, seg.offset, seg.start, seg.end, "audio_first")


def any_frame_source(db, video) -> Optional[Source]:
    """Something to grab a cover frame from without fetching anything."""
    from app.database import VideoSegment
    if not is_audio_first(video):
        return resolve(db, video, 0, 1, fetch=False) if video.storage_path and os.path.isfile(video.storage_path) else None
    seg = (db.query(VideoSegment).filter(VideoSegment.video_id == video.id).order_by(VideoSegment.start).first())
    if seg is None or not os.path.isfile(seg.path):
        return None
    return Source(seg.path, seg.offset, seg.start, seg.end, "audio_first")


def stored_files(db, video) -> List[str]:
    """Every file belonging to a video (for project deletion)."""
    from app.database import VideoSegment
    files = [video.storage_path] if video.storage_path else []
    files += [s.path for s in db.query(VideoSegment).filter(VideoSegment.video_id == video.id)]
    return files


def storage_used(db, video) -> int:
    return sum(os.path.getsize(p) for p in stored_files(db, video) if p and os.path.isfile(p))
