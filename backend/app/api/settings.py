"""Settings API router (GET/PUT /api/settings)."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError

from app.api.auth import current_user
from app.services import quotas
from app.config import AUTH_ENABLED, CLIPPILOT_STORAGE, UPLOADS_DIR, EXPORTS_DIR, TEMP_DIR, MODELS_DIR, FFMPEG_EXE
from app.services.accounts import CurrentUser
from app.settings_store import (SERVER_FIELDS, Settings, load_server_settings, load_settings, save_settings,
                                save_user_prefs)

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
    """Your settings. Server mode: your own preferences on top of the
    server-wide settings; `server_fields` are the ones only an
    administrator can change."""
    out = _with_info(load_settings())
    if AUTH_ENABLED:
        out["server_fields"] = list(SERVER_FIELDS)
        out["can_edit_server"] = user.is_admin
        out["personal"] = True
        if not user.is_admin:                   # server paths are for the administrator only
            out["info"] = {"video_encoder": out["info"]["video_encoder"]}
            out["read_only"] = True             # (older interface: server settings are read-only)
    return out


def _errors(e: ValidationError) -> str:
    return "; ".join(err["msg"] for err in e.errors())


@router.put("")
def update_settings(changes: dict, user: CurrentUser = Depends(current_user)):
    """Partial update: send only the fields you want to change.
    Desktop mode: everything is saved to settings.json, as before.
    Server mode: transcription model and speaker detection are server-wide
    (administrators only); everything else is saved as your own preference."""
    changes = {k: v for k, v in changes.items() if k in Settings.model_fields}
    if not AUTH_ENABLED:
        current = load_server_settings().model_dump()
        current.update(changes)
        try:
            new = Settings(**current)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=_errors(e))
        return _with_info(save_settings(new))

    server = {k: v for k, v in changes.items() if k in SERVER_FIELDS}
    personal = {k: v for k, v in changes.items() if k not in SERVER_FIELDS}
    if server:
        if not user.is_admin:
            raise HTTPException(status_code=403, detail=(
                "The transcription model and speaker detection apply to everyone on this server, "
                "so only an administrator can change them."))
        try:
            new_server = Settings(**{**load_server_settings().model_dump(), **server})
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=_errors(e))
        if "whisper_model" in server:
            quotas.check_whisper_setting(new_server.whisper_model)
    try:
        if personal:
            save_user_prefs(user.id, personal)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=_errors(e))
    if server:
        save_settings(new_server)
    return get_settings(user)
