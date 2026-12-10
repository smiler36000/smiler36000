"""Settings API router (GET/PUT /api/settings)."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError

from app.api.auth import current_user, require_admin
from app.services import quotas
from app.config import AUTH_ENABLED, CLIPPILOT_STORAGE, UPLOADS_DIR, EXPORTS_DIR, TEMP_DIR, MODELS_DIR, FFMPEG_EXE
from app.services.accounts import CurrentUser
from app.settings_store import Settings, load_settings, save_settings

router = APIRouter(tags=["settings"])


def _with_info(s: Settings) -> dict:
    from app.services.video.service import detect_encoder

    try:
        encoder = detect_encoder()
    except Exception as e:  # report, don't fail the settings page
        encoder = f"none ({e})"
    from app.services.video.subtitles import CAPTION_STYLES, FONTS

    return {
        **s.model_dump(),
        "caption_styles": {k: v["label"] for k, v in CAPTION_STYLES.items()},
        "caption_fonts": FONTS,
        "info": {
            "storage": str(CLIPPILOT_STORAGE),
            "uploads_dir": str(UPLOADS_DIR),
            "exports_dir": str(EXPORTS_DIR),
            "temp_dir": str(TEMP_DIR),
            "models_dir": str(MODELS_DIR),
            "ffmpeg": str(FFMPEG_EXE),
            "video_encoder": encoder,
        },
    }


@router.get("")
def get_settings(user: CurrentUser = Depends(current_user)):
    out = _with_info(load_settings())
    if AUTH_ENABLED and not user.is_admin:     # server paths are for the administrator only
        out["info"] = {"video_encoder": out["info"]["video_encoder"]}
        out["read_only"] = True
    return out


@router.put("")
def update_settings(changes: dict, _admin: CurrentUser = Depends(require_admin)):
    """These settings apply to the whole server, so only an administrator
    can change them (in desktop mode you are the administrator)."""
    # Partial update: send only the fields you want to change.
    current = load_settings().model_dump()
    current.update({k: v for k, v in changes.items() if k in Settings.model_fields})
    try:
        new = Settings(**current)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail="; ".join(err["msg"] for err in e.errors()))
    if "whisper_model" in changes:
        quotas.check_whisper_setting(new.whisper_model)
    return _with_info(save_settings(new))
