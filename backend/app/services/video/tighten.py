"""Pause and filler removal ("tightening") for exported clips.

Plans which parts of a clip to KEEP, using Whisper word timestamps:
  * a gap between words longer than `max_pause` is shortened so that only
    `keep_pad` seconds of breathing room remain on each side;
  * before cutting a gap, the audio loudness in it is checked: if the gap
    isn't actually quiet (laughter, music, a sound Whisper didn't transcribe),
    it is kept;
  * optional filler removal ("um", "uh"...) works only where Whisper wrote
    the filler down; Whisper often leaves fillers out of its transcript.

TimeMap converts times on the original clip to times on the shortened
clip, so captions, the face-following crop path and SRT files stay in sync.
Everything is local; the cutting itself is done by FFmpeg.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

FILLERS = {"um", "uh", "uhm", "umm", "erm", "er", "ah", "hmm", "mm", "mhm"}
MIN_SEGMENT = 0.25          # don't keep slivers shorter than this
QUIET_MARGIN_DB = 12        # a gap counts as quiet if this much below speech level


@dataclass
class TightenOptions:
    remove_pauses: bool = False
    max_pause: float = 0.6     # pauses longer than this are shortened
    keep_pad: float = 0.15     # seconds of silence kept on each side of a cut
    remove_fillers: bool = False

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "TightenOptions":
        d = d or {}
        o = cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})
        o.max_pause = max(0.3, min(float(o.max_pause), 3.0))
        o.keep_pad = max(0.05, min(float(o.keep_pad), o.max_pause / 2))
        return o

    @property
    def active(self) -> bool:
        return self.remove_pauses or self.remove_fillers


class TimeMap:
    """Maps clip-relative source times to times in the tightened output."""

    def __init__(self, segments: List[Tuple[float, float]]):
        self.segments = segments
        self.offsets, acc = [], 0.0
        for a, b in segments:
            self.offsets.append(acc)
            acc += b - a
        self.duration = acc

    def map(self, t: float) -> Optional[float]:
        """Output time for source time t, or None if t falls in a removed part."""
        for (a, b), off in zip(self.segments, self.offsets):
            if a - 1e-6 <= t <= b + 1e-6:
                return off + min(max(t - a, 0.0), b - a)
        return None

    def map_clamped(self, t: float) -> float:
        """Like map(), but a removed time snaps to the next kept moment."""
        for (a, b), off in zip(self.segments, self.offsets):
            if t <= b + 1e-6:
                return off + max(0.0, min(t - a, b - a))
        return self.duration


def _bare(word: str) -> str:
    return re.sub(r"[^\w]", "", word.lower())


def _quiet(envelope: Optional[Dict[str, Any]], a: float, b: float, speech_level: Optional[float]) -> bool:
    """True if the audio between absolute times a and b is clearly quieter than speech."""
    if not envelope or not envelope.get("db") or speech_level is None:
        return True  # no audio data: trust the word timings
    hop, db = envelope["hop"], envelope["db"]
    vals = db[int(a / hop): max(int(a / hop) + 1, int(b / hop))]
    if not vals:
        return True
    return max(vals) < speech_level - QUIET_MARGIN_DB


def plan_cuts(
    words: List[Dict[str, Any]],
    clip_start: float,
    clip_end: float,
    options: TightenOptions,
    envelope: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Tuple[float, float]], Dict[str, Any]]:
    """Segments to keep (clip-relative seconds) and statistics.

    If nothing would be removed, returns [(0, clip duration)]."""
    total = clip_end - clip_start
    full = [(0.0, total)]
    inside = [w for w in words or [] if clip_start <= (w["start"] + w["end"]) / 2 <= clip_end and (w.get("word") or "").strip()]
    stats = {"original_seconds": round(total, 2), "removed_pauses": 0, "removed_fillers": 0, "kept_noisy_gaps": 0}
    if not options.active or not inside:
        stats.update(final_seconds=round(total, 2), removed_seconds=0.0)
        return full, stats

    # speech level of this clip (median loudness at word midpoints)
    speech_level = None
    if envelope and envelope.get("db"):
        hop, db = envelope["hop"], envelope["db"]
        lv = sorted(db[int(((w["start"] + w["end"]) / 2) / hop)] for w in inside if int(((w["start"] + w["end"]) / 2) / hop) < len(db))
        speech_level = lv[len(lv) // 2] if lv else None

    removed: List[Tuple[float, float]] = []      # absolute times
    # fillers
    if options.remove_fillers:
        for w in inside:
            if _bare(w["word"]) in FILLERS:
                removed.append((w["start"], w["end"]))
                stats["removed_fillers"] += 1
    kept_words = [w for w in inside if not (options.remove_fillers and _bare(w["word"]) in FILLERS)]

    if options.remove_pauses and kept_words:
        bounds = [(clip_start, kept_words[0]["start"])]
        bounds += [(kept_words[i]["end"], kept_words[i + 1]["start"]) for i in range(len(kept_words) - 1)]
        bounds.append((kept_words[-1]["end"], clip_end))
        pad = options.keep_pad
        last = len(bounds) - 1
        for k, (a, b) in enumerate(bounds):
            if b - a <= options.max_pause:
                continue
            if not _quiet(envelope, a + pad, b - pad, speech_level):
                stats["kept_noisy_gaps"] += 1
                continue
            # Keep `pad` seconds next to speech. The clip's leading silence keeps
            # only the pad before the first word; trailing only after the last.
            cut_a = clip_start if k == 0 else a + pad
            cut_b = clip_end if k == last else b - pad
            if k == 0:
                cut_b = b - pad
            if k == last:
                cut_a = a + pad
            if cut_b - cut_a > 0.05:
                removed.append((cut_a, cut_b))
                stats["removed_pauses"] += 1

    # merge removed ranges and build kept segments (clip-relative)
    removed = sorted((max(clip_start, a), min(clip_end, b)) for a, b in removed if b > a)
    merged: List[List[float]] = []
    for a, b in removed:
        if merged and a <= merged[-1][1] + 0.01:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    segments, cursor = [], clip_start
    for a, b in merged:
        if a - cursor >= MIN_SEGMENT:
            segments.append((round(cursor - clip_start, 3), round(a - clip_start, 3)))
        cursor = max(cursor, b)
    if clip_end - cursor >= MIN_SEGMENT:
        segments.append((round(cursor - clip_start, 3), round(total, 3)))
    if not segments:
        stats.update(final_seconds=round(total, 2), removed_seconds=0.0)
        return full, stats

    final = sum(b - a for a, b in segments)
    stats.update(final_seconds=round(final, 2), removed_seconds=round(total - final, 2), segments=len(segments))
    return segments, stats


def remap_words(words: List[Dict[str, Any]], clip_start: float, tmap: TimeMap) -> List[Dict[str, Any]]:
    """Words re-timed onto the tightened clip (times start at 0). Words that
    fall inside removed parts (e.g. fillers) are dropped."""
    out = []
    for w in words or []:
        mid = (w["start"] + w["end"]) / 2 - clip_start
        if tmap.map(mid) is None:
            continue
        a = tmap.map_clamped(w["start"] - clip_start)
        b = tmap.map_clamped(w["end"] - clip_start)
        if b > a:
            out.append({**w, "start": round(a, 3), "end": round(b, 3)})
    return out


def remap_path(path: List[Tuple[float, float]], tmap: TimeMap) -> List[Tuple[float, float]]:
    """Face-follow crop path (clip-relative) re-timed onto the tightened clip."""
    out = []
    for t, x in path:
        m = tmap.map(t)
        if m is not None:
            out.append((round(m, 3), x))
    return out or [(0.0, path[0][1] if path else 0.5)]
