"""Brand kits: logo watermark, caption colours, optional intro/outro clips.

Stored on D: under ClipPilotData/brand:
  kits.json            list of kits (small JSON, written atomically)
  files/<id>_logo.png  logo, re-encoded as PNG (keeps transparency)
  files/<id>_intro.*   optional intro video (<= MAX_BUMPER_SECONDS)
  files/<id>_outro.*   optional outro video

Nothing here is required: an export with no brand kit renders exactly as before.
"""

import json
import logging
import os
import re
import threading
import uuid
from typing import Any, Dict, List, Optional

from app.config import CLIPPILOT_STORAGE

logger = logging.getLogger(__name__)

BRAND_DIR = CLIPPILOT_STORAGE / "brand"
FILES_DIR = BRAND_DIR / "files"
KITS_PATH = BRAND_DIR / "kits.json"
_lock = threading.Lock()

LOGO_MAX_BYTES = 5 * 1024 * 1024
LOGO_MAX_SIDE = 1024
BUMPER_MAX_BYTES = 300 * 1024 * 1024
MAX_BUMPER_SECONDS = 15.0
BUMPER_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")

DEFAULT_KIT: Dict[str, Any] = {
    "name": "My brand",
    "logo": None,                 # {"file", "width", "height"}
    "logo_position": "top-right",
    "logo_size": 18,              # % of the video width
    "logo_opacity": 0.85,
    "logo_margin": 4,             # % of the video width
    "use_caption_colors": False,
    "text_color": "#FFFFFF",
    "accent_color": "#FFD400",
    "intro": None,                # {"file", "duration", "has_audio", "width", "height"}
    "outro": None,
}


class BrandError(ValueError):
    pass


def _load() -> List[Dict[str, Any]]:
    if not KITS_PATH.is_file():
        return []
    try:
        data = json.loads(KITS_PATH.read_text(encoding="utf-8"))
        return [k for k in data if isinstance(k, dict) and k.get("id")]
    except Exception as e:
        logger.warning(f"Ignoring unreadable brand kits file: {e}")
        return []


def _save(kits: List[Dict[str, Any]]) -> None:
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    tmp = KITS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(kits, indent=2), encoding="utf-8")
    tmp.replace(KITS_PATH)


def _with_defaults(kit: Dict[str, Any]) -> Dict[str, Any]:
    return {**DEFAULT_KIT, **kit}


def kit_owner(kit: Dict[str, Any]) -> int:
    """Kits from before accounts belong to the built-in admin account."""
    if kit.get("owner_id"):
        return int(kit["owner_id"])
    from app.database import owner_user_id
    return owner_user_id()


def list_kits(owner_id: Optional[int] = None) -> List[Dict[str, Any]]:
    """All kits, or only one account's kits."""
    with _lock:
        kits = [_with_defaults(k) for k in _load()]
    return kits if owner_id is None else [k for k in kits if kit_owner(k) == owner_id]


def get_kit(kit_id: Optional[str], owner_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """The kit, or None if it doesn't exist (or belongs to someone else when
    owner_id is given)."""
    if not kit_id:
        return None
    for k in list_kits():
        if k["id"] == kit_id:
            return k if owner_id is None or kit_owner(k) == owner_id else None
    return None


def validate_fields(fields: Dict[str, Any]) -> Dict[str, Any]:
    """Check user-editable fields; returns the cleaned subset."""
    out: Dict[str, Any] = {}
    if "name" in fields:
        name = " ".join(str(fields["name"] or "").split())[:60]
        if not name:
            raise BrandError("Name can't be empty")
        out["name"] = name
    if "logo_position" in fields:
        if fields["logo_position"] not in POSITIONS:
            raise BrandError("Unknown logo position")
        out["logo_position"] = fields["logo_position"]
    for key, lo, hi in (("logo_size", 5, 40), ("logo_margin", 0, 15)):
        if key in fields:
            v = float(fields[key])
            if not lo <= v <= hi:
                raise BrandError(f"{key} must be between {lo} and {hi}")
            out[key] = round(v, 1)
    if "logo_opacity" in fields:
        v = float(fields["logo_opacity"])
        if not 0.1 <= v <= 1.0:
            raise BrandError("Logo opacity must be between 0.1 and 1")
        out["logo_opacity"] = round(v, 2)
    if "use_caption_colors" in fields:
        out["use_caption_colors"] = bool(fields["use_caption_colors"])
    for key in ("text_color", "accent_color"):
        if key in fields:
            if not isinstance(fields[key], str) or not _COLOR.match(fields[key]):
                raise BrandError(f"{key} must look like #RRGGBB")
            out[key] = fields[key].upper()
    return out


def create_kit(name: str, owner_id: Optional[int] = None) -> Dict[str, Any]:
    fields = validate_fields({"name": name or "My brand"})
    if owner_id is None:
        from app.database import owner_user_id
        owner_id = owner_user_id()
    with _lock:
        kits = _load()
        kit = {**DEFAULT_KIT, **fields, "id": uuid.uuid4().hex[:12], "owner_id": owner_id}
        kits.append(kit)
        _save(kits)
    return kit


def update_kit(kit_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    clean = validate_fields(fields)
    return _patch(kit_id, clean)


def _patch(kit_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        kits = _load()
        for i, k in enumerate(kits):
            if k["id"] == kit_id:
                kits[i] = {**k, **changes}
                _save(kits)
                return _with_defaults(kits[i])
    raise KeyError(kit_id)


def delete_kit(kit_id: str) -> None:
    """Remove the kit and the files that were uploaded into it."""
    with _lock:
        kits = _load()
        kit = next((k for k in kits if k["id"] == kit_id), None)
        if kit is None:
            raise KeyError(kit_id)
        _save([k for k in kits if k["id"] != kit_id])
    for slot in ("logo", "intro", "outro"):
        _remove_file(kit.get(slot))


def file_path(entry: Optional[Dict[str, Any]]) -> Optional[str]:
    """Absolute path of a kit's logo/intro/outro, or None if missing."""
    if not entry or not entry.get("file"):
        return None
    name = os.path.basename(entry["file"])          # never trust stored paths
    path = FILES_DIR / name
    return str(path) if path.is_file() else None


def _remove_file(entry: Optional[Dict[str, Any]]) -> None:
    p = file_path(entry)
    if p:
        try:
            os.remove(p)
        except OSError as e:
            logger.warning(f"Couldn't remove brand file {p}: {e}")


# ------------------------------------------------------------------ logo

def save_logo(kit_id: str, data: bytes) -> Dict[str, Any]:
    """Decode an uploaded image (PNG/JPG/WebP/BMP), shrink if huge, store as PNG."""
    import cv2
    import numpy as np

    if get_kit(kit_id) is None:
        raise KeyError(kit_id)
    if not data:
        raise BrandError("The file is empty")
    if len(data) > LOGO_MAX_BYTES:
        raise BrandError("Logo is too large (max 5 MB)")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None or img.ndim not in (2, 3):
        raise BrandError("Not a readable image (use PNG, JPG or WebP)")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    elif img.shape[2] != 4:
        raise BrandError("Unsupported image format")
    if img.dtype != np.uint8:                      # 16-bit PNGs
        img = (img / 257).astype(np.uint8)
    h, w = img.shape[:2]
    if min(h, w) < 16:
        raise BrandError("Logo is too small (at least 16 px)")
    scale = min(1.0, LOGO_MAX_SIDE / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]
    ok, png = cv2.imencode(".png", img)
    if not ok:
        raise BrandError("Couldn't convert the logo to PNG")

    FILES_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{kit_id}_logo_{uuid.uuid4().hex[:6]}.png"
    tmp = FILES_DIR / (name + ".part")
    tmp.write_bytes(png.tobytes())
    os.replace(tmp, FILES_DIR / name)
    old = get_kit(kit_id).get("logo")
    entry = {"file": name, "width": int(w), "height": int(h)}
    kit = _patch(kit_id, {"logo": entry})
    _remove_file(old)
    return kit


def remove_slot(kit_id: str, slot: str) -> Dict[str, Any]:
    if slot not in ("logo", "intro", "outro"):
        raise BrandError("Unknown item")
    kit = get_kit(kit_id)
    if kit is None:
        raise KeyError(kit_id)
    updated = _patch(kit_id, {slot: None})
    _remove_file(kit.get(slot))
    return updated


# ------------------------------------------------------------------ intro / outro

def bumper_part_path(kit_id: str, slot: str, ext: str) -> str:
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    return str(FILES_DIR / f"{kit_id}_{slot}_{uuid.uuid4().hex[:6]}.part{ext}")


def accept_bumper(kit_id: str, slot: str, part_path: str, ext: str) -> Dict[str, Any]:
    """Probe an uploaded intro/outro; keep it if it is a short, readable video."""
    from app.services.video.service import FFmpegError, probe_video

    if slot not in ("intro", "outro"):
        raise BrandError("Unknown item")
    kit = get_kit(kit_id)
    if kit is None:
        raise KeyError(kit_id)
    try:
        info = probe_video(part_path)
    except FFmpegError as e:
        raise BrandError(f"Not a readable video file: {e}")
    if not info.get("width"):
        raise BrandError("The file has no video stream")
    dur = info.get("duration") or 0.0
    if dur <= 0.2:
        raise BrandError("The video is too short")
    if dur > MAX_BUMPER_SECONDS + 0.05:
        raise BrandError(f"Intros and outros can be up to {int(MAX_BUMPER_SECONDS)} seconds (this one is {dur:.1f} s)")
    final = part_path.replace(f".part{ext}", ext)
    os.replace(part_path, final)
    entry = {"file": os.path.basename(final), "duration": round(dur, 3), "has_audio": bool(info.get("has_audio")),
             "width": info["width"], "height": info["height"]}
    updated = _patch(kit_id, {slot: entry})
    _remove_file(kit.get(slot))
    return updated


# ------------------------------------------------------------------ export helpers

def render_options(kit: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What the renderer needs from a kit (absolute paths, only files that exist)."""
    if not kit:
        return None
    logo = file_path(kit.get("logo"))
    intro = file_path(kit.get("intro"))
    outro = file_path(kit.get("outro"))
    out = {
        "logo": {"path": logo, "position": kit["logo_position"], "size": kit["logo_size"],
                 "opacity": kit["logo_opacity"], "margin": kit["logo_margin"]} if logo else None,
        "intro": {"path": intro, **{k: kit["intro"][k] for k in ("duration", "has_audio")}} if intro else None,
        "outro": {"path": outro, **{k: kit["outro"][k] for k in ("duration", "has_audio")}} if outro else None,
    }
    return out if any(out.values()) else None


def caption_colors(kit: Optional[Dict[str, Any]]) -> Dict[str, str]:
    if not kit or not kit.get("use_caption_colors"):
        return {}
    return {"text_color": kit["text_color"], "accent_color": kit["accent_color"]}
