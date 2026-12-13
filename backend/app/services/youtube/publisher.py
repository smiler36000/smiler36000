"""YouTube Publishing Studio: per-clip drafts, publishing thumbnails, and the
background job that uploads a finished clip with the official resumable
upload protocol.

Safety rules this module keeps:
  * only clips the user selected and confirmed are published (the API checks
    `confirm` and an explicit clip list; this module never picks clips);
  * one publication per (user, channel, clip): a unique idempotency key, so a
    retry or a double click never uploads twice;
  * the upload session address is saved *before* any video bytes are sent, and
    the YouTube video id the moment Google returns it, so an interrupted job
    resumes the same upload instead of starting a second one;
  * the job re-checks that the publication, the connection and the clip all
    belong to the same user before contacting Google;
  * the thumbnail is set only after the video exists, and its result is kept
    separately (a thumbnail failure never hides a successful upload).
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.services.youtube import crypto, google, quota
from app.services.youtube.google import GoogleError, ReconnectNeeded
from app.services.youtube.quota import QuotaExhausted

logger = logging.getLogger(__name__)

TITLE_MAX = 100
DESCRIPTION_MAX_BYTES = 5000
TAGS_MAX_CHARS = 500
THUMB_MAX_BYTES = 2 * 1024 * 1024
THUMB_MIN_WIDTH = 640
PRIVACY = ("public", "unlisted", "private")
# Assignable YouTube categories (US list; ids are the same everywhere,
# availability per region is checked by YouTube at upload time).
CATEGORIES = {
    "1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music", "15": "Pets & Animals", "17": "Sports",
    "19": "Travel & Events", "20": "Gaming", "22": "People & Blogs", "23": "Comedy", "24": "Entertainment",
    "25": "News & Politics", "26": "Howto & Style", "27": "Education", "28": "Science & Technology",
    "29": "Nonprofits & Activism",
}
DEFAULT_CATEGORY = "22"
BACKOFF = (2, 6, 15)               # in-job waits after a temporary error (seconds)
THUMB_WAIT_POLLS = 6               # wait for YouTube to process the video before setting a thumbnail
THUMB_WAIT_SECONDS = 15
ACTIVE = ("pending", "uploading")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ThumbnailRejected(ValueError):
    pass


class DraftInvalid(ValueError):
    pass


# ---------------------------------------------------------------- exports / files

def finished_exports(db, clip) -> list:
    from app.database import Export
    out = []
    for e in (db.query(Export).filter(Export.clip_id == clip.id, Export.status == "completed")
              .order_by(Export.id.desc()).all()):
        if e.export_path and os.path.isfile(e.export_path) and \
                all(os.path.normcase(e.export_path) != os.path.normcase(o.export_path) for o in out):
            out.append(e)
    return out


def export_label(path: str) -> str:
    import re
    m = re.search(r"_(9x16|1x1|16x9)", os.path.basename(path or ""), re.IGNORECASE)
    return m.group(1).replace("x", ":") if m else "MP4"


def chosen_export(db, clip, export_id: Optional[int] = None):
    exports = finished_exports(db, clip)
    if export_id is not None:
        return next((e for e in exports if e.id == export_id), None)
    return exports[0] if exports else None


# ---------------------------------------------------------------- text helpers

def clean_title(t: Any) -> str:
    t = " ".join(str(t or "").replace("<", "").replace(">", "").split())
    return t[:TITLE_MAX]


def clean_description(d: Any) -> str:
    d = str(d or "").replace("<", "").replace(">", "").strip()
    raw = d.encode("utf-8")[:DESCRIPTION_MAX_BYTES]
    return raw.decode("utf-8", "ignore")


def clean_tags(tags: Any) -> List[str]:
    """YouTube allows 500 characters of tags; a tag with spaces counts its quotes."""
    out: List[str] = []
    total = 0
    for t in tags or []:
        t = " ".join(str(t).replace(",", " ").replace("<", "").replace(">", "").lstrip("#").split())[:100]
        if not t or t.lower() in (x.lower() for x in out):
            continue
        cost = len(t) + (2 if " " in t else 0) + (1 if out else 0)
        if total + cost > TAGS_MAX_CHARS:
            break
        out.append(t)
        total += cost
    return out


def clean_hashtags(tags: Any) -> List[str]:
    from app.services.studio.package import clean_hashtags as _ch
    return _ch(tags)


def full_description(description: str, hashtags: List[str]) -> str:
    """Hashtags go at the end of the description, where YouTube reads them."""
    desc = clean_description(description)
    missing = [h for h in hashtags if h.lower() not in desc.lower()]
    if missing:
        desc = (desc + "\n\n" if desc else "") + " ".join(missing)
    return clean_description(desc)


# ---------------------------------------------------------------- drafts

def _studio(clip) -> Dict[str, Any]:
    return dict(clip.studio or {})


def draft(db, clip) -> Dict[str, Any]:
    """The clip's saved publishing details, or a starting point taken only
    from what ClipPilot already stored for it (Creator Studio choices, the
    clip's own metadata, its title). Nothing is made up here."""
    st = _studio(clip)
    saved = dict(st.get("publish") or {})
    sel = st.get("selected") or {}
    meta = clip.social_metadata or {}
    exp = chosen_export(db, clip, saved.get("export_id"))
    vertical = bool(exp and export_label(exp.export_path) == "9:16")
    base = {
        "title": clean_title((sel.get("title_shorts") if vertical else sel.get("title_long"))
                             or sel.get("title_shorts") or sel.get("title_long") or clip.title or ""),
        "description": sel.get("description") or meta.get("description") or "",
        "hashtags": list(sel.get("hashtags") or meta.get("hashtags") or []),
        "tags": list(sel.get("tags") or []),
        "category_id": DEFAULT_CATEGORY,
        "privacy": "private",
        "made_for_kids": False,
        "thumbnail": None,
        "export_id": None,
    }
    out = {**base, **{k: v for k, v in saved.items() if k in base}}
    out["saved"] = bool(saved)
    out["updated_at"] = saved.get("updated_at")
    thumb = out.get("thumbnail") or None
    if thumb and not publish_thumb_path(clip.id, thumb.get("file")).is_file():
        thumb = None
    out["thumbnail"] = thumb
    return out


def save_draft(db, clip, data: Dict[str, Any]) -> Dict[str, Any]:
    st = _studio(clip)
    cur = dict(st.get("publish") or {})
    if "title" in data and data["title"] is not None:
        cur["title"] = clean_title(data["title"])
    if "description" in data and data["description"] is not None:
        cur["description"] = clean_description(data["description"])
    if "hashtags" in data and data["hashtags"] is not None:
        cur["hashtags"] = clean_hashtags(data["hashtags"])
    if "tags" in data and data["tags"] is not None:
        cur["tags"] = clean_tags(data["tags"])
    if data.get("category_id") is not None:
        if str(data["category_id"]) not in CATEGORIES:
            raise DraftInvalid("Unknown YouTube category.")
        cur["category_id"] = str(data["category_id"])
    if data.get("privacy") is not None:
        if data["privacy"] not in PRIVACY:
            raise DraftInvalid("Privacy must be public, unlisted or private.")
        cur["privacy"] = data["privacy"]
    if data.get("made_for_kids") is not None:
        cur["made_for_kids"] = bool(data["made_for_kids"])
    if "export_id" in data:
        eid = data["export_id"]
        if eid is not None and chosen_export(db, clip, int(eid)) is None:
            raise DraftInvalid("That rendered file isn't available for this clip.")
        cur["export_id"] = eid
    cur["updated_at"] = utcnow().isoformat()
    st["publish"] = cur
    clip.studio = st
    db.commit()
    return draft(db, clip)


def _set_thumb_in_draft(db, clip, info: Optional[Dict[str, Any]]) -> None:
    st = _studio(clip)
    cur = dict(st.get("publish") or {})
    cur["thumbnail"] = info
    cur["updated_at"] = utcnow().isoformat()
    st["publish"] = cur
    clip.studio = st
    db.commit()


def suggest(db, clip) -> Dict[str, Any]:
    """Suggestions from the clip's real transcript: Creator Studio's
    transcript analysis (offline heuristics), plus the local AI's ideas when
    it has run for this clip. Returned for the user to accept or edit."""
    from app.services.studio import package as pk
    text = pk.clip_text(db, clip)
    if not text:
        raise DraftInvalid("This clip has no transcript words, so there is nothing to base suggestions on.")
    state = pk.run_analysis(db, clip)
    gen = state.get("generated") or {}
    exp = chosen_export(db, clip, (state.get("publish") or {}).get("export_id"))
    vertical = bool(exp and export_label(exp.export_path) == "9:16")
    titles = (gen.get("titles_shorts") if vertical else gen.get("titles_long")) or gen.get("titles_shorts") or []
    out = {
        "source": "transcript",
        "titles": [clean_title(t) for t in titles][:5],
        "description": clean_description(gen.get("description") or ""),
        "hashtags": clean_hashtags(gen.get("hashtags") or []),
        "tags": clean_tags(gen.get("tags") or []),
        "category_hint": None,
    }
    meta = clip.social_metadata or {}
    if meta.get("method") == "ai" and meta.get("ai_status") == "done":
        out["ai"] = {"titles": [clean_title(t) for t in meta.get("titles") or []][:5],
                     "description": clean_description(meta.get("description") or ""),
                     "hashtags": clean_hashtags(meta.get("hashtags") or [])}
    out["ai_status"] = meta.get("ai_status")
    return out


# ---------------------------------------------------------------- thumbnails

def _clip_dir(clip_id: int) -> Path:
    from app.services.studio import thumbnails as th
    return th.clip_dir(clip_id)


def publish_thumb_path(clip_id: int, name: Optional[str]) -> Path:
    d = _clip_dir(clip_id)
    name = os.path.basename(name or "")
    if not name.startswith("publish_thumb") or not name.endswith((".jpg", ".png")):
        return d / "__none__"
    return d / name


def validate_image(data: bytes) -> Tuple[str, str, int, int, List[str]]:
    """(mime, ext, width, height, warnings) or ThumbnailRejected.
    YouTube: JPG/PNG, at most 2 MB, 16:9 recommended, 640 px wide or more."""
    from PIL import Image, UnidentifiedImageError
    if not data:
        raise ThumbnailRejected("The image is empty.")
    if len(data) > THUMB_MAX_BYTES:
        raise ThumbnailRejected(f"The image is {len(data) / 1024 / 1024:.1f} MB; YouTube accepts thumbnails up to 2 MB.")
    if data[:3] == b"\xff\xd8\xff":
        mime, ext, fmt = "image/jpeg", "jpg", "JPEG"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        mime, ext, fmt = "image/png", "png", "PNG"
    else:
        raise ThumbnailRejected("Thumbnails must be JPG or PNG images.")
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format != fmt:
                raise ThumbnailRejected("The file's contents don't match a JPG or PNG image.")
            im.load()
            w, h = im.size
    except (UnidentifiedImageError, OSError):
        raise ThumbnailRejected("The image file is damaged or unreadable.")
    if w < THUMB_MIN_WIDTH:
        raise ThumbnailRejected(f"The image is {w} px wide; YouTube needs at least {THUMB_MIN_WIDTH} px.")
    warnings = []
    if h and abs(w / h - 16 / 9) > 0.03:
        warnings.append(f"The image is {w}x{h}; YouTube recommends 16:9 (1280x720). It may be cropped or letterboxed.")
    return mime, ext, w, h, warnings


def store_thumbnail(db, clip, data: bytes, source: str, label: str = "") -> Dict[str, Any]:
    mime, ext, w, h, warnings = validate_image(data)
    d = _clip_dir(clip.id)
    d.mkdir(parents=True, exist_ok=True)
    name = f"publish_thumb_{uuid.uuid4().hex[:10]}.{ext}"
    tmp = d / (name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, d / name)
    old = (draft(db, clip).get("thumbnail") or {}).get("file")
    info = {"file": name, "source": source, "label": label, "mime": mime, "width": w, "height": h,
            "size": len(data), "warnings": warnings, "set_at": utcnow().isoformat()}
    _set_thumb_in_draft(db, clip, info)
    if old and old != name:
        try:
            publish_thumb_path(clip.id, old).unlink()
        except OSError:
            pass
    return info


def _jpeg_under_limit(img) -> bytes:
    from app.services.studio import thumbnails as th
    for q in (92, 85, 78, 70, 60):
        data, _ = th.encode(img, "jpg", quality=q)
        if len(data) <= THUMB_MAX_BYTES:
            return data
    raise ThumbnailRejected("Couldn't make the thumbnail small enough for YouTube's 2 MB limit.")


def thumbnail_from_current(db, clip) -> Dict[str, Any]:
    """The clip's existing design (Creator Studio / AI assistant / Gallery)."""
    from app.api.gallery import thumbnail_file
    path = thumbnail_file(clip)
    if not path and clip.thumbnail_spec:
        from app.services.assistant.tasks import render_and_save
        spec = render_and_save(clip, clip.thumbnail_spec)
        path = str(_clip_dir(clip.id) / spec["_file"])
    if not path or not os.path.isfile(path):
        raise ThumbnailRejected("This clip has no thumbnail design yet. Generate one or open the thumbnail editor.")
    with open(path, "rb") as f:
        data = f.read()
    return store_thumbnail(db, clip, data, "current", "Clip's thumbnail design")


def thumbnail_generate(db, clip, video, style: str = "bold") -> Dict[str, Any]:
    """A new design: best real frame + words from the transcript (Creator Studio's auto design)."""
    from app.services.studio import package as pk
    spec = pk.auto_thumbnail_spec(db, clip, video, style)
    data, _mime, _warn = pk.thumbnail_bytes(spec, clip.id, "jpg")
    return store_thumbnail(db, clip, data, "generated", f"Generated ({style})")


def thumbnail_from_frame(db, clip, frame: str) -> Dict[str, Any]:
    """A plain frame of the clip, filled to 1280x720."""
    from PIL import Image
    from app.services.studio import thumbnails as th
    p = th.frame_path(clip.id, frame)
    if not p.is_file():
        raise ThumbnailRejected("That frame is no longer available; load the frames again.")
    with Image.open(p) as im:
        img = im.convert("RGB")
        scale = max(th.W / img.width, th.H / img.height)
        img = img.resize((max(th.W, round(img.width * scale)), max(th.H, round(img.height * scale))))
        left, top = (img.width - th.W) // 2, (img.height - th.H) // 2
        img = img.crop((left, top, left + th.W, top + th.H))
    return store_thumbnail(db, clip, _jpeg_under_limit(img), "frame", "Frame from the clip")


def thumbnail_clear(db, clip) -> None:
    old = (draft(db, clip).get("thumbnail") or {}).get("file")
    _set_thumb_in_draft(db, clip, None)
    if old:
        try:
            publish_thumb_path(clip.id, old).unlink()
        except OSError:
            pass


# ---------------------------------------------------------------- publications

def idempotency_key(owner_id: int, channel_id: str, clip_id: int) -> str:
    return hashlib.sha256(f"clippilot-yt|{owner_id}|{channel_id}|{clip_id}".encode()).hexdigest()


def resource(pub) -> Dict[str, Any]:
    tags = clean_tags(pub.tags or [])
    snippet: Dict[str, Any] = {"title": pub.title, "description": pub.description or "", "categoryId": pub.category_id}
    if tags:
        snippet["tags"] = tags
    return {"snippet": snippet,
            "status": {"privacyStatus": pub.privacy, "selfDeclaredMadeForKids": bool(pub.made_for_kids)}}


def _validate_for_publish(d: Dict[str, Any]) -> Optional[str]:
    if not clean_title(d.get("title")):
        return "Add a title first."
    if d.get("privacy") not in PRIVACY:
        return "Choose public, unlisted or private."
    if str(d.get("category_id")) not in CATEGORIES:
        return "Choose a category."
    return None


def _copy_thumb(pub, clip_id: int, info: Optional[Dict[str, Any]]) -> None:
    from app import config
    if not info:
        pub.thumbnail_file, pub.thumbnail_status = None, "none"
        return
    src = publish_thumb_path(clip_id, info.get("file"))
    if not src.is_file():
        pub.thumbnail_file, pub.thumbnail_status = None, "none"
        return
    d = config.YOUTUBE_DIR / f"pub_{pub.id}"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"thumbnail{src.suffix}"
    shutil.copyfile(src, dst)
    pub.thumbnail_file, pub.thumbnail_status, pub.thumbnail_message = str(dst), "pending", None


def _apply_draft(pub, clip, d: Dict[str, Any], export) -> None:
    pub.title = clean_title(d["title"])
    pub.description = full_description(d.get("description") or "", clean_hashtags(d.get("hashtags") or []))
    pub.tags = clean_tags(d.get("tags") or [])
    pub.category_id = str(d.get("category_id") or DEFAULT_CATEGORY)
    pub.privacy = d["privacy"]
    pub.made_for_kids = bool(d.get("made_for_kids"))
    pub.export_id = export.id
    pub.file_path = export.export_path


def create_publications(db, owner_id: int, conn, clip_ids: List[int], batch_id: str):
    """Queue the given clips (already owner-checked by the caller's session).
    Returns (queued, skipped). Never uploads anything twice."""
    from sqlalchemy.exc import IntegrityError
    from app.database import Clip, Project, YouTubePublication
    queued, skipped = [], []
    for cid in dict.fromkeys(clip_ids):
        clip = db.get(Clip, cid)
        if clip is None:
            skipped.append({"clip_id": cid, "reason": "Clip not found."})
            continue
        d = draft(db, clip)
        problem = _validate_for_publish(d)
        export = chosen_export(db, clip, d.get("export_id"))
        if export is None:
            problem = problem or "Render (export) this clip first; there's no finished video file to upload."
        if problem:
            skipped.append({"clip_id": cid, "reason": problem})
            continue
        key = idempotency_key(owner_id, conn.channel_id, clip.id)
        pub = db.query(YouTubePublication).filter(YouTubePublication.idempotency_key == key).first()
        if pub is not None:
            if pub.status == "completed":
                skipped.append({"clip_id": cid, "reason": "Already published to this channel.",
                                "publication_id": pub.id, "video_id": pub.video_id})
                continue
            if pub.status in ACTIVE:
                skipped.append({"clip_id": cid, "reason": "Already being published.", "publication_id": pub.id})
                continue
            # failed or cancelled: queue the same publication again (a retry)
            if not pub.video_id and not pub.upload_session_enc:
                _apply_draft(pub, clip, d, export)        # nothing sent yet: use the latest edits
                _copy_thumb(pub, clip.id, d.get("thumbnail"))
            pub.connection_id = conn.id
            pub.batch_id, pub.status, pub.progress, pub.message, pub.error_code = batch_id, "pending", pub.progress, "Waiting to upload", None
            pub.completed_at = None
            db.commit()
        else:
            project = db.get(Project, clip.project_id)
            pub = YouTubePublication(owner_id=owner_id, connection_id=conn.id, channel_id=conn.channel_id,
                                     clip_id=clip.id, project_id=clip.project_id,
                                     project_name=project.name if project else None, batch_id=batch_id,
                                     idempotency_key=key, status="pending", message="Waiting to upload",
                                     title="", privacy="private")
            _apply_draft(pub, clip, d, export)
            db.add(pub)
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                skipped.append({"clip_id": cid, "reason": "Already being published."})
                continue
            _copy_thumb(pub, clip.id, d.get("thumbnail"))
            db.commit()
        queued.append(pub)
    return queued, skipped


# ---------------------------------------------------------------- the job

def _set(db, pub, status: str, message: str, code: Optional[str] = None) -> None:
    pub.status = status
    pub.message = (message or "")[:1000]
    if code is not None:
        pub.error_code = code
    if status in ("completed", "failed", "cancelled"):
        pub.completed_at = utcnow()
    db.commit()


def _ownership_problem(db, pub, conn, need_clip: bool = True) -> Optional[str]:
    from app.database import Clip, Export, Project
    if conn is None or conn.owner_id != pub.owner_id or conn.channel_id != pub.channel_id:
        return "This publication doesn't match your connected YouTube channel. Connect your channel again."
    if not need_clip:
        return None
    clip = db.get(Clip, pub.clip_id) if pub.clip_id else None
    project = db.get(Project, clip.project_id) if clip else None
    if clip is None or project is None:
        return "The clip was deleted."
    if project.owner_id != pub.owner_id:
        return "This clip doesn't belong to you."
    export = db.get(Export, pub.export_id) if pub.export_id else None
    if export is None or export.clip_id != clip.id:
        return "The rendered file for this clip is gone. Render it again, then retry."
    return None


def _finish_upload(db, pub, conn, video: Dict[str, Any]) -> None:
    status = video.get("status") or {}
    pub.video_id = video.get("id")
    pub.privacy_result = status.get("privacyStatus")
    pub.upload_status = status.get("uploadStatus")
    pub.upload_session_enc = None
    pub.bytes_sent = pub.bytes_total or pub.bytes_sent
    pub.progress = 95 if pub.thumbnail_file else 100
    db.commit()                                   # the video id is safe before anything else happens
    if pub.privacy != "private" and pub.privacy_result == "private":
        conn.privacy_locked = True
        conn.message = ("YouTube set an upload to private although it was sent as "
                        f"{pub.privacy}. This happens when the Google Cloud project hasn't passed YouTube's "
                        "API audit (or the channel has a restriction). See YOUTUBE_STUDIO.md.")
        db.commit()


def _sleep(cancel: threading.Event, seconds: float) -> bool:
    """Wait; True if cancelled meanwhile."""
    return cancel.wait(seconds) if seconds > 0 else cancel.is_set()


def _upload(db, pub, conn, cancel: threading.Event) -> bool:
    """Send the video (resuming a stored session). True when the video exists."""
    path = pub.file_path
    if not path or not os.path.isfile(path):
        raise OSError("The rendered video file was moved or deleted. Render the clip again, then retry.")
    size = os.path.getsize(path)
    uri = crypto.decrypt(pub.upload_session_enc) if pub.upload_session_enc else None
    start = 0
    if uri and pub.bytes_total and pub.bytes_total != size:
        uri = None                                # the file changed: that session can't be completed
        pub.upload_session_enc = None
    if uri:
        state, val = google.query_session(google.access_token(db, conn), uri, size)
        if state == "done":
            _finish_upload(db, pub, conn, val)
            return True
        if state == "partial":
            start = val
            pub.message = f"Resuming the upload at {start * 100 // max(1, size)}%"
        else:
            uri, pub.upload_session_enc = None, None
            pub.message = "The earlier upload session expired; starting the upload again"
        db.commit()
    if not uri:
        quota.reserve_upload(db)
        uri = google.start_session(google.access_token(db, conn), resource(pub), size)
        pub.upload_session_enc = crypto.encrypt(uri)
        pub.session_started_at, pub.bytes_total, pub.bytes_sent = utcnow(), size, 0
        pub.message = "Uploading"
        db.commit()                               # saved before any bytes are sent
        start = 0
    errors = 0
    with open(path, "rb") as f:
        while True:
            if cancel.is_set():
                _set(db, pub, "cancelled", "Cancelled. Retry continues the upload where it stopped.")
                return False
            if start >= size:
                state, val = google.query_session(google.access_token(db, conn), uri, size)
            else:
                f.seek(start)
                data = f.read(google.CHUNK)
                try:
                    state, val = google.put_chunk(google.access_token(db, conn), uri, data, start, size)
                except GoogleError as e:
                    if not e.transient or errors >= len(BACKOFF):
                        raise
                    errors += 1
                    pub.message = f"Temporary problem, retrying ({errors}/{len(BACKOFF)}): {e}"[:900]
                    db.commit()
                    if _sleep(cancel, BACKOFF[errors - 1]):
                        continue
                    state, val = google.query_session(google.access_token(db, conn), uri, size)
            if state == "done":
                _finish_upload(db, pub, conn, val)
                return True
            if state == "expired":
                pub.upload_session_enc = None
                db.commit()
                raise GoogleError("The upload session expired at YouTube; a retry will start a new one (temporary).",
                                  404, "sessionExpired", True)
            start = int(val)
            pub.bytes_sent = start
            pub.progress = min(94, start * 95 // max(1, size))
            pub.message = f"Uploading {pub.progress}%"
            db.commit()


def _thumbnail(db, pub, conn, cancel: threading.Event) -> None:
    pub.thumbnail_status, pub.thumbnail_message = "pending", "Setting the thumbnail"
    db.commit()
    try:
        if not pub.thumbnail_file or not os.path.isfile(pub.thumbnail_file):
            raise ThumbnailRejected("The thumbnail image for this publication is missing.")
        with open(pub.thumbnail_file, "rb") as f:
            data = f.read()
        mime, _ext, _w, _h, _warn = validate_image(data)
        # Google: set a Short's thumbnail after processing finished
        for _ in range(THUMB_WAIT_POLLS):
            quota.reserve_units(db, "videos.list")
            v = google.video_status(google.access_token(db, conn), pub.video_id)
            proc = ((v or {}).get("processingDetails") or {}).get("processingStatus")
            if v and (v.get("status") or {}).get("privacyStatus"):
                pub.privacy_result = v["status"]["privacyStatus"]
                pub.upload_status = v["status"].get("uploadStatus") or pub.upload_status
                db.commit()
            if proc != "processing" or _sleep(cancel, THUMB_WAIT_SECONDS):
                break
        quota.reserve_units(db, "thumbnails.set")
        res = google.set_thumbnail(google.access_token(db, conn), pub.video_id, data, mime)
        if res.get("items"):
            pub.thumbnail_status, pub.thumbnail_message = "uploaded", "YouTube confirmed the thumbnail."
        else:
            pub.thumbnail_status, pub.thumbnail_message = "failed", "YouTube didn't confirm the thumbnail."
    except ThumbnailRejected as e:
        pub.thumbnail_status, pub.thumbnail_message = "failed", str(e)
    except QuotaExhausted as e:
        pub.thumbnail_status, pub.thumbnail_message = "failed", str(e)
    except GoogleError as e:
        if e.reason in ("quotaExceeded",):
            quota.mark_exhausted(db, "units")
        pub.thumbnail_status, pub.thumbnail_message = "failed", str(e)
    db.commit()


def _fail_google(db, pub, e: GoogleError) -> None:
    if e.reason == "quotaExceeded":
        quota.mark_exhausted(db, "units")
    if e.reason == "uploadLimitExceeded":
        quota.mark_exhausted(db, "uploads")
    _set(db, pub, "failed", str(e), e.reason or "google_error")


def run_publish_job(pub_id: int, cancel: threading.Event) -> None:
    from app.database import SessionLocal, YouTubeConnection, YouTubePublication
    db = SessionLocal()
    try:
        pub = db.get(YouTubePublication, pub_id)
        if pub is None:
            return
        if cancel.is_set():
            _set(db, pub, "cancelled", "Cancelled before it started.")
            return
        conn = db.get(YouTubeConnection, pub.connection_id)
        problem = _ownership_problem(db, pub, conn, need_clip=not pub.video_id)
        if problem:
            _set(db, pub, "failed", problem, "ownership")
            return
        pub.status, pub.started_at, pub.error_code = "uploading", pub.started_at or utcnow(), None
        pub.message = "Starting the upload"
        db.commit()
        try:
            if not pub.video_id:
                if not _upload(db, pub, conn, cancel):
                    return
            if pub.thumbnail_file and pub.thumbnail_status != "uploaded":
                _thumbnail(db, pub, conn, cancel)
            msg = "Published to YouTube"
            if pub.privacy_result and pub.privacy_result != pub.privacy:
                msg += f" (YouTube set it to {pub.privacy_result}, not {pub.privacy})"
            if pub.thumbnail_status == "failed":
                msg += ". The thumbnail wasn't set: " + (pub.thumbnail_message or "")
            pub.progress = 100
            _set(db, pub, "completed", msg, "")
        except QuotaExhausted as e:
            _set(db, pub, "failed", str(e), f"quota_{e.kind}")
        except ReconnectNeeded as e:
            _set(db, pub, "failed", str(e), "reconnect")
        except GoogleError as e:
            _fail_google(db, pub, e)
        except crypto.TokenCryptoError as e:
            _set(db, pub, "failed", f"Stored YouTube credentials can't be read ({e}). Connect YouTube again.", "crypto")
        except OSError as e:
            _set(db, pub, "failed", str(e) if "Render" in str(e) else f"Couldn't read the video file: {e}", "file")
    finally:
        db.close()


def run_thumbnail_job(pub_id: int, cancel: threading.Event) -> None:
    """Only (re)set the thumbnail of an already uploaded video."""
    from app.database import SessionLocal, YouTubeConnection, YouTubePublication
    db = SessionLocal()
    try:
        pub = db.get(YouTubePublication, pub_id)
        if pub is None or not pub.video_id:
            return
        conn = db.get(YouTubeConnection, pub.connection_id)
        problem = _ownership_problem(db, pub, conn, need_clip=False)
        if problem:
            pub.thumbnail_status, pub.thumbnail_message = "failed", problem
            db.commit()
            return
        try:
            _thumbnail(db, pub, conn, cancel)
        except (ReconnectNeeded, crypto.TokenCryptoError) as e:
            pub.thumbnail_status, pub.thumbnail_message = "failed", str(e)
            db.commit()
    finally:
        db.close()


def recover_interrupted(resumed=()) -> None:
    """At start-up: publications left running by the last run that the queue
    isn't resuming are marked failed; retrying them resumes the upload."""
    from app.database import SessionLocal, YouTubePublication
    keep = set(resumed)
    db = SessionLocal()
    try:
        for p in db.query(YouTubePublication).filter(YouTubePublication.status.in_(ACTIVE)):
            if ("youtube_publish", p.id) in keep:
                continue
            p.status, p.completed_at = "failed", utcnow()
            p.message = "Interrupted by a restart. Retry continues the upload where it stopped."
            p.error_code = "interrupted"
        for p in db.query(YouTubePublication).filter(YouTubePublication.thumbnail_status == "pending",
                                                      YouTubePublication.status.in_(["completed", "failed", "cancelled"])):
            if ("youtube_thumbnail", p.id) in keep:
                continue
            p.thumbnail_status, p.thumbnail_message = "failed", "Interrupted by a restart. Retry the thumbnail."
        db.commit()
    finally:
        db.close()


def register_jobs() -> None:
    from app.database import YouTubePublication
    from app.utils.job_manager import publish_manager
    owner = lambda db, i: getattr(db.get(YouTubePublication, i), "owner_id", None)   # noqa: E731
    publish_manager.register("youtube_publish", run_publish_job, model=YouTubePublication, owner=owner)
    publish_manager.register("youtube_thumbnail", run_thumbnail_job, retries=0, owner=owner)


def new_batch_id() -> str:
    return uuid.uuid4().hex[:16]
