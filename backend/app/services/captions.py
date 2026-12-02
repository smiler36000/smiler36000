"""Caption data for clips: which words to show, and with which style.

A clip's caption words come from the video's Whisper transcript, unless the
user edited them in the Clip Editor (stored on the clip as `caption_words`).
Caption style options come from the clip's last-used `caption_settings`, or
the defaults in Settings.
"""

from typing import Any, Dict, List, Optional

from app.database import Clip, Transcript
from app.services.video.subtitles import CaptionOptions


def default_caption_options() -> CaptionOptions:
    from app.settings_store import load_settings

    s = load_settings()
    return CaptionOptions.from_dict({
        "style": s.caption_style,
        "position": s.caption_position,
        "size": s.caption_size,
        "uppercase": s.caption_uppercase,
        "highlight_keywords": s.caption_keywords,
    })


def caption_options_for(clip: Clip, override: Optional[Dict[str, Any]] = None) -> CaptionOptions:
    """Defaults <- clip's saved settings <- explicit override."""
    merged = default_caption_options().to_dict()
    merged.update(clip.caption_settings or {})
    merged.update(override or {})
    return CaptionOptions.from_dict(merged)


def transcript_for(db, clip: Clip) -> Optional[Transcript]:
    return db.query(Transcript).filter(Transcript.video_id == clip.video_id).first()


def caption_words_for(db, clip: Clip) -> tuple:
    """(words, segments, edited): the words to caption this clip with."""
    t = transcript_for(db, clip)
    segments = (t.segments or []) if t else []
    if clip.caption_words:
        return clip.caption_words, segments, True
    return ((t.word_timestamps or []) if t else []), segments, False


def words_in_clip(words: List[Dict[str, Any]], start: float, end: float) -> List[Dict[str, Any]]:
    return [
        {"word": (w.get("word") or "").strip(), "start": round(float(w["start"]), 2), "end": round(float(w["end"]), 2)}
        for w in words or []
        if (w.get("word") or "").strip() and start <= (w.get("start", 0) + w.get("end", 0)) / 2 <= end
    ]
