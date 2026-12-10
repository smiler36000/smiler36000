"""User settings, stored as JSON in ClipPilotData/settings.json (on D:).

Every setting here is actually used by the backend:
- whisper_model            -> transcription model size
- min/target/max duration  -> clip detection window
- max_clips                -> number of clips suggested per video
- aspect_ratio             -> default export framing
- burn_subtitles           -> default export captions
- video_quality            -> export encoder quality
"""

import json
import logging
import threading
from contextvars import ContextVar
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.config import CLIPPILOT_STORAGE

logger = logging.getLogger(__name__)

SETTINGS_PATH = CLIPPILOT_STORAGE / "settings.json"
_lock = threading.Lock()

AspectRatio = Literal["9:16", "1:1", "16:9"]

# Clip length presets offered on the "Ready to analyse" screen
LENGTH_PRESETS = {
    "short": {"label": "Short (15-30 s)", "min_clip_duration": 15, "default_target_duration": 18,
              "ideal_max_duration": 28, "max_clip_duration": 30},
    "medium": {"label": "Medium (30-60 s)", "min_clip_duration": 30, "default_target_duration": 35,
               "ideal_max_duration": 50, "max_clip_duration": 60},
    "long": {"label": "Long (60-90 s)", "min_clip_duration": 60, "default_target_duration": 65,
             "ideal_max_duration": 85, "max_clip_duration": 90},
}
Quality = Literal["low", "medium", "high"]


class Settings(BaseModel):
    whisper_model: Literal["tiny", "base", "small"] = "tiny"
    min_clip_duration: int = Field(15, ge=5, le=120)
    target_clip_duration: int = Field(30, ge=5, le=180)
    max_clip_duration: int = Field(60, ge=10, le=180)
    max_clips: int = Field(5, ge=1, le=50)
    aspect_ratio: AspectRatio = "9:16"
    burn_subtitles: bool = True
    video_quality: Quality = "medium"
    # Caption defaults (each clip can override them in the Clip Editor)
    caption_style: Literal["clean", "highlight", "pop", "boxed", "bold", "minimal", "karaoke", "podcast"] = "highlight"
    caption_position: Literal["bottom", "middle", "top"] = "bottom"
    caption_size: Literal["small", "medium", "large"] = "medium"
    caption_uppercase: bool = False
    caption_keywords: bool = True
    # Smart reframing default: auto = follow faces when found, else centre
    reframe_mode: Literal["auto", "center", "follow", "split", "manual"] = "auto"
    # Tightening and audio
    remove_pauses: bool = False
    max_pause: float = Field(0.6, ge=0.3, le=3.0)
    remove_fillers: bool = False
    normalize_audio: bool = True
    # Export format and branding (Phase 6)
    export_resolution: Literal["1080", "720"] = "1080"
    export_fps: Literal[30, 60] = 30          # 60 is used only for 50/60 fps sources
    brand_kit_id: Optional[str] = None        # default brand kit for exports (None = no branding)
    # Speaker detection during analysis (experimental, optional models)
    detect_speakers: bool = False
    # Speed vs quality for analysis and renders: fast | balanced | high (see services/perf.py)
    processing_mode: Literal["fast", "balanced", "high"] = "balanced"

    @model_validator(mode="after")
    def _check_durations(self):
        if not (self.min_clip_duration <= self.target_clip_duration <= self.max_clip_duration):
            raise ValueError("Durations must satisfy min <= target <= max")
        return self

    def detection_config(self) -> dict:
        return {
            "min_clip_duration": self.min_clip_duration,
            "default_target_duration": self.target_clip_duration,
            "ideal_max_duration": min(self.target_clip_duration + 15, self.max_clip_duration),
            "max_clip_duration": self.max_clip_duration,
            "max_clips_per_video": self.max_clips,
        }


# ---------------------------------------------------------------- server vs personal (Phase C)
#
# Desktop mode: one settings.json, exactly as before.
# Server mode: settings.json holds the server-wide settings (and everyone's
# starting defaults). Each user's own choices for everything except
# SERVER_FIELDS are kept in user_preferences and layered on top.
# load_settings() picks the user up from the request or the job being run
# (see settings_owner), so callers don't need to pass it.

SERVER_FIELDS = ("whisper_model", "detect_speakers")   # CPU/RAM use of the whole server: admin only
_owner: ContextVar[Optional[int]] = ContextVar("clippilot_settings_owner", default=None)
_UNSET = object()


def set_settings_owner(user_id: Optional[int]):
    """Whose preferences load_settings() uses in this request / job thread."""
    return _owner.set(user_id)


def reset_settings_owner(token) -> None:
    _owner.reset(token)


def user_prefs(user_id: int) -> dict:
    from app.database import SessionLocal, UserPreference
    with SessionLocal() as db:
        row = db.get(UserPreference, user_id)
        return dict(row.data or {}) if row is not None else {}


def _personal(data: dict) -> dict:
    return {k: v for k, v in data.items() if k in Settings.model_fields and k not in SERVER_FIELDS}


def load_settings(owner_id=_UNSET) -> Settings:
    base = load_server_settings()
    from app import config
    if not config.AUTH_ENABLED:
        return base
    uid = _owner.get() if owner_id is _UNSET else owner_id
    prefs = _personal(user_prefs(uid)) if uid is not None else {}
    if not prefs:
        return base
    try:
        return Settings(**{**base.model_dump(), **prefs})
    except Exception as e:
        logger.warning(f"Ignoring invalid preferences of user {uid} ({e})")
        return base


def save_user_prefs(user_id: int, changes: dict) -> Settings:
    """Merge `changes` (personal fields only) into the user's preferences.
    Raises pydantic.ValidationError if the result isn't valid."""
    from app.database import SessionLocal, UserPreference
    current = load_settings(user_id).model_dump()
    merged = {**current, **_personal(changes)}
    Settings(**merged)                       # validate before saving
    with SessionLocal() as db:
        row = db.get(UserPreference, user_id)
        mine = {**(dict(row.data or {}) if row else {}), **_personal(changes)}
        if row is None:
            db.add(UserPreference(user_id=user_id, data=mine))
        else:
            row.data = mine
        db.commit()
    return load_settings(user_id)


def load_server_settings() -> Settings:
    with _lock:
        if SETTINGS_PATH.is_file():
            try:
                return Settings(**json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
            except Exception as e:
                logger.warning(f"Ignoring invalid settings file ({e}); using defaults")
        return Settings()


def save_settings(new: Settings) -> Settings:
    with _lock:
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(new.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)
    return new
