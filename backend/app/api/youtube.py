"""YouTube Publishing Studio API (official YouTube Data API v3 + Google OAuth 2.0).

GET    /api/youtube/status                       setup state, connected channel, quota
POST   /api/youtube/connect                      start Google sign-in (returns the URL)
GET    /api/youtube/oauth/callback               Google's redirect back (state checked)
POST   /api/youtube/disconnect                   revoke and forget the tokens
GET    /api/youtube/library                      all projects and clips with statuses
GET    /api/youtube/clips/{clip_id}/draft        publishing details of a clip
PUT    /api/youtube/clips/{clip_id}/draft
POST   /api/youtube/clips/{clip_id}/suggest      suggestions from the transcript (local AI optional)
POST   /api/youtube/clips/{clip_id}/thumbnail/{current|generate|frame|upload}
GET    /api/youtube/clips/{clip_id}/thumbnail    the chosen publishing thumbnail
DELETE /api/youtube/clips/{clip_id}/thumbnail
POST   /api/youtube/publish                      queue confirmed clips
GET    /api/youtube/publications                 history (?batch_id=)
GET    /api/youtube/publications/{publication_id}
GET    /api/youtube/publications/{publication_id}/thumbnail
POST   /api/youtube/publications/{publication_id}/retry
POST   /api/youtube/publications/{publication_id}/retry-thumbnail
POST   /api/youtube/publications/{publication_id}/cancel

Every route works through the signed-in user's database session, which only
sees that user's projects, clips, connections and publications (see
app.database._criteria); a row of someone else's is a 404. Tokens and upload
session addresses never appear in a response.
"""

import os
import secrets
from datetime import timedelta
from typing import List, Literal, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import config
from app.api.auth import current_user
from app.database import (Clip, Export, Project, SessionLocal, Video, YouTubeConnection, YouTubeOAuthState,
                          YouTubePublication, get_db)
from app.services.accounts import CurrentUser
from app.services.media_source import MediaUnavailable
from app.services.youtube import crypto, google, publisher as pb, quota
from app.services.youtube.google import GoogleError
from app.utils.job_manager import publish_manager

router = APIRouter(tags=["youtube"])

STATE_MINUTES = 10
MAX_BATCH = 200


# ---------------------------------------------------------------- helpers

def _iso(dt):
    return dt.isoformat() if dt else None


def _connection(db: Session) -> Optional[YouTubeConnection]:
    """The user's current channel (their session only sees their own)."""
    return (db.query(YouTubeConnection).filter(YouTubeConnection.status != "disconnected")
            .order_by(YouTubeConnection.id.desc()).first())


def _conn_dict(c: Optional[YouTubeConnection]) -> Optional[dict]:
    if c is None:
        return None
    return {"id": c.id, "channel_id": c.channel_id, "channel_title": c.channel_title,
            "channel_thumbnail": c.channel_thumbnail, "status": c.status, "privacy_locked": bool(c.privacy_locked),
            "message": c.message, "connected_at": _iso(c.created_at),
            "channel_url": f"https://www.youtube.com/channel/{c.channel_id}"}


def _clip(db: Session, clip_id: int) -> Clip:
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip


def _pub(db: Session, publication_id: int) -> YouTubePublication:
    p = db.get(YouTubePublication, publication_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Publication not found")
    return p


def pub_dict(p: YouTubePublication, channel_title: Optional[str] = None) -> dict:
    vid = p.video_id
    can_retry = p.status in ("failed", "cancelled")
    return {
        "id": p.id, "clip_id": p.clip_id, "project_id": p.project_id, "project_name": p.project_name,
        "batch_id": p.batch_id, "title": p.title, "privacy": p.privacy, "privacy_result": p.privacy_result,
        "category_id": p.category_id, "made_for_kids": bool(p.made_for_kids),
        "status": p.status, "progress": p.progress, "message": p.message, "error_code": p.error_code or None,
        "bytes_sent": p.bytes_sent, "bytes_total": p.bytes_total, "resumable": bool(p.upload_session_enc),
        "video_id": vid,
        "video_url": f"https://www.youtube.com/watch?v={vid}" if vid else None,
        "studio_url": f"https://studio.youtube.com/video/{vid}/edit" if vid else None,
        "upload_status": p.upload_status,
        "thumbnail_status": p.thumbnail_status, "thumbnail_message": p.thumbnail_message,
        "thumbnail_url": f"/api/youtube/publications/{p.id}/thumbnail" if p.thumbnail_file else None,
        "frame_url": f"/api/media/clips/{p.clip_id}/thumbnail.jpg" if p.clip_id else None,
        "channel_id": p.channel_id, "channel_title": channel_title,
        "created_at": _iso(p.created_at), "started_at": _iso(p.started_at), "completed_at": _iso(p.completed_at),
        "can_retry": can_retry,
        "can_retry_thumbnail": bool(vid) and p.status == "completed" and p.thumbnail_status in ("failed", "none"),
        "can_cancel": p.status in pb.ACTIVE,
    }


def _thumb_error(e: Exception) -> HTTPException:
    if isinstance(e, MediaUnavailable):
        return HTTPException(status_code=409, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------- status / connect

@router.get("/status")
def status(db: Session = Depends(get_db)):
    conn = _connection(db)
    return {
        "configured": google.configured(),
        "redirect_uri": google.redirect_uri(),
        "scopes": google.SCOPES,
        "connection": _conn_dict(conn),
        "quota": quota.summary(db),
        "max_parallel_uploads": config.YOUTUBE_MAX_UPLOADS,
        "categories": pb.CATEGORIES,
        "default_category": pb.DEFAULT_CATEGORY,
        "thumbnail_max_bytes": pb.THUMB_MAX_BYTES,
        "server_mode": config.AUTH_ENABLED,
        "setup_help": None if google.configured() else (
            "YouTube publishing needs your own Google Cloud OAuth client. Set CLIPPILOT_GOOGLE_CLIENT_ID and "
            "CLIPPILOT_GOOGLE_CLIENT_SECRET (and CLIPPILOT_PUBLIC_URL on a server), then restart ClipPilot. "
            "Step-by-step: YOUTUBE_STUDIO.md."),
    }


class ConnectBody(BaseModel):
    origin: Optional[str] = None      # the page's own address, to come back to after Google


def _return_origin(request: Request, origin: Optional[str]) -> str:
    """Where to send the browser after Google: only this server, the public
    URL, the allowed origins, or the dev server in desktop mode."""
    if not origin:
        return ""
    origin = origin.rstrip("/")
    own = f"{request.url.scheme}://{request.headers.get('host', '')}"
    allowed = {own, config.PUBLIC_URL, *config.ALLOWED_ORIGINS}
    if not config.AUTH_ENABLED:
        allowed |= {"http://localhost:5173", "http://127.0.0.1:5173"}
    return origin if origin in allowed else ""


@router.post("/connect")
def connect(body: ConnectBody, request: Request, db: Session = Depends(get_db),
            user: CurrentUser = Depends(current_user)):
    if not google.configured():
        raise HTTPException(status_code=409, detail=status(db)["setup_help"])
    state = secrets.token_urlsafe(32)
    now = google.utcnow()
    db.query(YouTubeOAuthState).filter(YouTubeOAuthState.expires_at < now - timedelta(days=1)).delete(
        synchronize_session=False)
    db.add(YouTubeOAuthState(owner_id=user.id, state_hash=crypto.sha256_hex(state),
                             return_to=_return_origin(request, body.origin),
                             expires_at=now + timedelta(minutes=STATE_MINUTES)))
    db.commit()
    return {"url": google.authorization_url(state), "redirect_uri": google.redirect_uri()}


def _back(dest: str, **params) -> RedirectResponse:
    return RedirectResponse(f"{dest}/publish?{urlencode(params)}", status_code=303)


def _aware(dt):
    from datetime import timezone
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


def complete_oauth(user: Optional[CurrentUser], state: str, code: str, error: str) -> tuple:
    """(return origin, query params for /publish). Separate from the route so
    it can be tested without a browser."""
    db = SessionLocal()           # states are looked up across users, then checked against the user
    try:
        row = (db.query(YouTubeOAuthState).filter(YouTubeOAuthState.state_hash == crypto.sha256_hex(state or "-"))
               .first())
        dest = (row.return_to or "") if row else ""
        if row is None or row.used_at is not None or _aware(row.expires_at) < google.utcnow():
            return dest, {"youtube_error": "This Google sign-in link has expired or was already used. Click Connect again."}
        row.used_at = google.utcnow()                    # single use, even when it fails below
        db.commit()
        if user is None:
            return dest, {"youtube_error": "Sign in to ClipPilot first, then click Connect again."}
        if user.id != row.owner_id:
            return dest, {"youtube_error": "This Google sign-in was started from a different ClipPilot account. "
                                           "Nothing was connected."}
        if error:
            return dest, {"youtube_error": "Google sign-in was cancelled." if error == "access_denied"
                          else f"Google returned an error ({error[:60]})."}
        if not code:
            return dest, {"youtube_error": "Google didn't send an authorization code. Click Connect again."}
        try:
            tok = google.exchange_code(code)
        except GoogleError as e:
            return dest, {"youtube_error": str(e)}
        granted = set((tok.get("scope") or "").split())
        missing = [s for s in google.SCOPES if s not in granted]
        if missing:
            for t in (tok.get("refresh_token"), tok.get("access_token")):
                if t:
                    google.revoke(t)
            return dest, {"youtube_error": "ClipPilot needs both permissions (upload videos, see your channel). "
                                           "Connect again and leave both boxes ticked."}
        if not tok.get("refresh_token"):
            return dest, {"youtube_error": "Google didn't return a long-term token. Remove ClipPilot at "
                                           "myaccount.google.com/permissions, then connect again."}
        try:
            ch = google.my_channel(tok["access_token"])
        except GoogleError as e:
            google.revoke(tok["refresh_token"])
            return dest, {"youtube_error": str(e)}
        mine = db.query(YouTubeConnection).filter(YouTubeConnection.owner_id == user.id).all()
        conn = next((c for c in mine if c.channel_id == ch["id"]), None)
        for c in mine:                                    # one connected channel per user
            if c is not conn and c.status != "disconnected":
                c.status, c.refresh_token_enc, c.access_token_enc = "disconnected", None, None
        if conn is None:
            conn = YouTubeConnection(owner_id=user.id, channel_id=ch["id"])
            db.add(conn)
        conn.channel_title, conn.channel_thumbnail = ch.get("title"), ch.get("thumbnail")
        conn.refresh_token_enc = crypto.encrypt(tok["refresh_token"])
        conn.access_token_enc = crypto.encrypt(tok["access_token"])
        conn.access_expires_at = google.utcnow() + timedelta(seconds=int(tok.get("expires_in") or 3600))
        conn.scopes = " ".join(sorted(granted))
        conn.status, conn.message = "active", None
        db.commit()
        return dest, {"connected": "1"}
    finally:
        db.close()


@router.get("/oauth/callback")
async def oauth_callback(request: Request, state: str = "", code: str = "", error: str = ""):
    user = getattr(request.state, "user", None)
    dest, params = await run_in_threadpool(complete_oauth, user, state, code, error)
    return _back(dest, **params)


@router.post("/disconnect")
def disconnect(db: Session = Depends(get_db)):
    conn = _connection(db)
    if conn is None:
        raise HTTPException(status_code=404, detail="No YouTube channel is connected.")
    revoked = False
    try:
        token = crypto.decrypt(conn.refresh_token_enc) if conn.refresh_token_enc else None
        revoked = google.revoke(token) if token else False
    except crypto.TokenCryptoError:
        pass
    conn.status, conn.refresh_token_enc, conn.access_token_enc, conn.access_expires_at = "disconnected", None, None, None
    conn.message = None
    db.commit()
    return {"disconnected": True, "revoked_at_google": revoked}


# ---------------------------------------------------------------- library

def _processing(exports: List[Export]) -> dict:
    done = [e for e in exports if e.status == "completed" and e.export_path and os.path.isfile(e.export_path)]
    latest = exports[0] if exports else None
    if latest is not None and latest.status in ("pending", "processing"):
        st = "rendering"
    elif done:
        st = "rendered"
    elif latest is not None and latest.status == "completed":
        st = "file_missing"
    elif latest is not None and latest.status == "failed":
        st = "failed"
    else:
        st = "not_rendered"
    return {"status": st, "progress": latest.progress if latest is not None and st == "rendering" else None,
            "files": [{"export_id": e.id, "label": pb.export_label(e.export_path),
                       "size": os.path.getsize(e.export_path), "completed_at": _iso(e.completed_at)} for e in done]}


@router.get("/library")
def library(db: Session = Depends(get_db)):
    conn = _connection(db)
    projects = db.query(Project).order_by(Project.created_at.desc()).all()
    clips = db.query(Clip).order_by(Clip.created_at.desc()).all()
    by_clip: dict = {}
    for e in db.query(Export).order_by(Export.id.desc()).all():
        by_clip.setdefault(e.clip_id, []).append(e)
    pubs: dict = {}
    if conn is not None:
        for p in (db.query(YouTubePublication).filter(YouTubePublication.channel_id == conn.channel_id)
                  .order_by(YouTubePublication.id.desc()).all()):
            pubs.setdefault(p.clip_id, p)
    names = {p.id: p.name for p in projects}
    items = []
    for c in clips:
        st = dict(c.studio or {})
        saved = st.get("publish") or {}
        thumb = saved.get("thumbnail") or None
        if thumb and not pb.publish_thumb_path(c.id, thumb.get("file")).is_file():
            thumb = None
        p = pubs.get(c.id)
        title = saved.get("title") or (st.get("selected") or {}).get("title_shorts") or c.title
        items.append({
            "id": c.id, "project_id": c.project_id, "project_name": names.get(c.project_id),
            "title": c.title, "publish_title": title, "duration": c.end_time - c.start_time,
            "created_at": _iso(c.created_at), "score": c.score,
            "frame_url": f"/api/media/clips/{c.id}/thumbnail.jpg",
            "processing": _processing(by_clip.get(c.id, [])),
            "thumbnail": ({"status": "chosen", "source": thumb.get("source"),
                           "url": f"/api/youtube/clips/{c.id}/thumbnail?v={thumb.get('file')}",
                           "warnings": thumb.get("warnings") or []} if thumb else
                          {"status": "design" if c.thumbnail_spec else "none", "source": None, "url": None,
                           "warnings": []}),
            "draft_saved": bool(saved),
            "privacy": saved.get("privacy") or "private",
            "youtube": pub_dict(p, conn.channel_title if conn else None) if p else None,
        })
    return {"projects": [{"id": p.id, "name": p.name, "created_at": _iso(p.created_at)} for p in projects],
            "clips": items, "connection": _conn_dict(conn)}


# ---------------------------------------------------------------- drafts

class DraftBody(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    hashtags: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    category_id: Optional[str] = None
    privacy: Optional[Literal["public", "unlisted", "private"]] = None
    made_for_kids: Optional[bool] = None
    export_id: Optional[int] = None


def _draft_out(db: Session, clip: Clip) -> dict:
    d = pb.draft(db, clip)
    t = d.get("thumbnail")
    if t:
        d["thumbnail"] = {**t, "url": f"/api/youtube/clips/{clip.id}/thumbnail?v={t['file']}"}
    exports = pb.finished_exports(db, clip)
    chosen = pb.chosen_export(db, clip, d.get("export_id"))
    d["exports"] = [{"export_id": e.id, "label": pb.export_label(e.export_path), "size": os.path.getsize(e.export_path),
                     "completed_at": _iso(e.completed_at)} for e in exports]
    d["chosen_export_id"] = chosen.id if chosen else None
    d["clip"] = {"id": clip.id, "project_id": clip.project_id, "title": clip.title,
                 "duration": clip.end_time - clip.start_time, "has_design": bool(clip.thumbnail_spec),
                 "frame_url": f"/api/media/clips/{clip.id}/thumbnail.jpg"}
    from app.services.ai import llm
    d["local_ai_available"] = llm.available()
    d["ai_status"] = (clip.social_metadata or {}).get("ai_status")
    return d


@router.get("/clips/{clip_id}/draft")
def get_draft(clip_id: int, db: Session = Depends(get_db)):
    return _draft_out(db, _clip(db, clip_id))


@router.put("/clips/{clip_id}/draft")
def put_draft(clip_id: int, body: DraftBody, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    data = body.model_dump(exclude_unset=True)
    try:
        pb.save_draft(db, clip, data)
    except pb.DraftInvalid as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _draft_out(db, clip)


class SuggestBody(BaseModel):
    ai: bool = False     # also queue the optional local AI (if installed)


@router.post("/clips/{clip_id}/suggest")
async def suggest(clip_id: int, body: Optional[SuggestBody] = None, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    try:
        out = await run_in_threadpool(pb.suggest, db, clip)
    except pb.DraftInvalid as e:
        raise HTTPException(status_code=400, detail=str(e))
    if body is not None and body.ai:
        from app.services.ai import llm
        if not llm.available():
            out["ai_note"] = "The local AI model isn't installed, so these come from the transcript only."
        elif (clip.social_metadata or {}).get("ai_status") not in ("queued", "running"):
            llm.queue_metadata_job(db, clip.id)
            out["ai_status"] = "queued"
    return out


# ---------------------------------------------------------------- thumbnails

class GenerateBody(BaseModel):
    style: Literal["bold", "clean", "educational", "podcast", "entertainment", "reaction"] = "bold"


class FrameBody(BaseModel):
    frame: str


def _thumb_out(clip: Clip, info: dict) -> dict:
    return {**info, "url": f"/api/youtube/clips/{clip.id}/thumbnail?v={info['file']}"}


@router.post("/clips/{clip_id}/thumbnail/current")
async def thumb_current(clip_id: int, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    try:
        info = await run_in_threadpool(pb.thumbnail_from_current, db, clip)
    except (pb.ThumbnailRejected, ValueError, OSError, MediaUnavailable) as e:
        raise _thumb_error(e)
    return _thumb_out(clip, info)


@router.post("/clips/{clip_id}/thumbnail/generate")
async def thumb_generate(clip_id: int, body: GenerateBody, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    video = db.get(Video, clip.video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Source video missing")
    try:
        info = await run_in_threadpool(pb.thumbnail_generate, db, clip, video, body.style)
    except (pb.ThumbnailRejected, ValueError, OSError, MediaUnavailable) as e:
        raise _thumb_error(e)
    return _thumb_out(clip, info)


@router.post("/clips/{clip_id}/thumbnail/frame")
async def thumb_frame(clip_id: int, body: FrameBody, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    try:
        info = await run_in_threadpool(pb.thumbnail_from_frame, db, clip, body.frame)
    except (pb.ThumbnailRejected, ValueError, OSError) as e:
        raise _thumb_error(e)
    return _thumb_out(clip, info)


@router.post("/clips/{clip_id}/thumbnail/upload")
async def thumb_upload(clip_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    data = await file.read(pb.THUMB_MAX_BYTES + 1)
    try:
        info = await run_in_threadpool(pb.store_thumbnail, db, clip, data, "upload", (file.filename or "")[:80])
    except pb.ThumbnailRejected as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _thumb_out(clip, info)


@router.get("/clips/{clip_id}/thumbnail")
def thumb_file(clip_id: int, db: Session = Depends(get_db)):
    clip = _clip(db, clip_id)
    t = pb.draft(db, clip).get("thumbnail")
    if not t:
        raise HTTPException(status_code=404, detail="No publishing thumbnail chosen")
    p = pb.publish_thumb_path(clip.id, t.get("file"))
    return FileResponse(p, media_type=t.get("mime") or "image/jpeg", headers={"Cache-Control": "no-cache"})


@router.delete("/clips/{clip_id}/thumbnail")
def thumb_clear(clip_id: int, db: Session = Depends(get_db)):
    pb.thumbnail_clear(db, _clip(db, clip_id))
    return {"cleared": True}


# ---------------------------------------------------------------- publish

class PublishBody(BaseModel):
    clip_ids: List[int]
    confirm: bool = False


@router.post("/publish")
def publish(body: PublishBody, db: Session = Depends(get_db), user: CurrentUser = Depends(current_user)):
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Publishing needs your confirmation. Nothing was uploaded.")
    ids = list(dict.fromkeys(body.clip_ids))
    if not ids:
        raise HTTPException(status_code=400, detail="Select at least one clip.")
    if len(ids) > MAX_BATCH:
        raise HTTPException(status_code=400, detail=f"Publish at most {MAX_BATCH} clips at a time.")
    conn = _connection(db)
    if conn is None:
        raise HTTPException(status_code=409, detail="Connect a YouTube channel first.")
    if conn.status != "active":
        raise HTTPException(status_code=409, detail=conn.message or "Connect YouTube again before publishing.")
    q = quota.summary(db)
    if q["uploads_left"] < 1:
        raise HTTPException(status_code=429, detail="The daily YouTube upload limit for this app has been reached. "
                                                    "It resets at midnight Pacific Time.")
    batch = pb.new_batch_id()
    queued, skipped = pb.create_publications(db, user.id, conn, ids, batch)
    for p in queued:
        publish_manager.submit("youtube_publish", p.id, owner_id=user.id)
    warning = None
    if len(queued) > q["uploads_left"]:
        warning = (f"Only {q['uploads_left']} uploads are left in today's YouTube quota; the rest will fail "
                   "with a quota message and can be retried after midnight Pacific Time.")
    return {"batch_id": batch, "queued": [pub_dict(db.get(YouTubePublication, p.id), conn.channel_title) for p in queued],
            "skipped": skipped, "quota_warning": warning}


@router.get("/publications")
def publications(batch_id: Optional[str] = None, limit: int = 200, db: Session = Depends(get_db)):
    q = db.query(YouTubePublication)
    if batch_id:
        q = q.filter(YouTubePublication.batch_id == batch_id)
    rows = q.order_by(YouTubePublication.id.desc()).limit(max(1, min(limit, 1000))).all()
    titles = {c.id: c.channel_title for c in db.query(YouTubeConnection).all()}
    return [pub_dict(p, titles.get(p.connection_id)) for p in rows]


@router.get("/publications/{publication_id}")
def publication(publication_id: int, db: Session = Depends(get_db)):
    p = _pub(db, publication_id)
    c = db.get(YouTubeConnection, p.connection_id)
    return pub_dict(p, c.channel_title if c else None)


@router.get("/publications/{publication_id}/thumbnail")
def publication_thumbnail(publication_id: int, db: Session = Depends(get_db)):
    p = _pub(db, publication_id)
    if not p.thumbnail_file or not os.path.isfile(p.thumbnail_file):
        raise HTTPException(status_code=404, detail="No thumbnail")
    return FileResponse(p.thumbnail_file, media_type="image/png" if p.thumbnail_file.endswith(".png") else "image/jpeg")


def _usable_connection(db: Session, p: YouTubePublication) -> YouTubeConnection:
    conn = _connection(db)
    if conn is None or conn.status != "active":
        raise HTTPException(status_code=409, detail="Connect your YouTube channel first.")
    if conn.channel_id != p.channel_id:
        raise HTTPException(status_code=409, detail="This was published to a different channel than the one "
                                                    "connected now. Connect that channel to retry.")
    return conn


@router.post("/publications/{publication_id}/retry")
def retry(publication_id: int, db: Session = Depends(get_db)):
    p = _pub(db, publication_id)
    if p.status not in ("failed", "cancelled"):
        raise HTTPException(status_code=409, detail="Only failed or cancelled publications can be retried.")
    conn = _usable_connection(db, p)
    p.connection_id = conn.id
    p.status, p.message, p.error_code, p.completed_at = "pending", (
        "Waiting to resume the upload" if p.upload_session_enc else
        "Waiting (the video is already on YouTube; only the remaining steps run)" if p.video_id else
        "Waiting to upload"), None, None
    db.commit()
    publish_manager.submit("youtube_publish", p.id, owner_id=p.owner_id)
    return pub_dict(p, conn.channel_title)


@router.post("/publications/{publication_id}/retry-thumbnail")
def retry_thumbnail(publication_id: int, db: Session = Depends(get_db)):
    p = _pub(db, publication_id)
    if not p.video_id or p.status != "completed":
        raise HTTPException(status_code=409, detail="The video has to be on YouTube before its thumbnail can be set.")
    if p.thumbnail_status == "pending":
        raise HTTPException(status_code=409, detail="The thumbnail is already being set.")
    conn = _usable_connection(db, p)
    clip = db.get(Clip, p.clip_id) if p.clip_id else None
    if clip is not None and pb.draft(db, clip).get("thumbnail"):
        pb._copy_thumb(p, clip.id, pb.draft(db, clip)["thumbnail"])      # the clip's current choice
    if not p.thumbnail_file or not os.path.isfile(p.thumbnail_file):
        raise HTTPException(status_code=409, detail="Choose a thumbnail for this clip first.")
    p.connection_id = conn.id
    p.thumbnail_status, p.thumbnail_message = "pending", "Waiting to set the thumbnail"
    db.commit()
    publish_manager.submit("youtube_thumbnail", p.id, owner_id=p.owner_id)
    return pub_dict(p, conn.channel_title)


@router.post("/publications/{publication_id}/cancel")
def cancel(publication_id: int, db: Session = Depends(get_db)):
    p = _pub(db, publication_id)
    if p.status not in pb.ACTIVE:
        raise HTTPException(status_code=409, detail="This publication isn't running.")
    if not publish_manager.cancel("youtube_publish", p.id):
        p.status, p.message, p.completed_at = "cancelled", "Cancelled.", google.utcnow()
        db.commit()
    return {"cancelling": True}
