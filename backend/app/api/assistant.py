"""AI Editing Assistant API.

POST /api/assistant/sessions                  start a conversation (optionally for a project)
GET  /api/assistant/sessions?project_id=N     latest conversation for a project
GET  /api/assistant/sessions/{id}             conversation + messages
PUT  /api/assistant/sessions/{id}             switch video / active clip
POST /api/assistant/sessions/{id}/messages    send an instruction -> verified results
GET  /api/assistant/sessions/{id}/activity    clips, jobs, renders, tasks (real statuses)
GET  /api/assistant/sessions/{id}/history     edit history (undo / restore)
POST /api/assistant/sessions/{id}/undo
POST /api/assistant/sessions/{id}/restore/{n}
POST /api/assistant/sessions/{id}/music       add a music track you have the rights to
DELETE /api/assistant/sessions/{id}/music
GET  /api/assistant/clips/{clip_id}/thumbnail.jpg   the clip's current assistant thumbnail
GET  /api/assistant/capabilities

Instructions are interpreted by local rules (app.services.assistant.parser):
no cloud AI service, no cost, nothing sent off this computer.
"""

import os
import zlib
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import MUSIC_DIR
from app.database import (AssistantMessage, AssistantSession, AssistantTask, Clip, Export, ProcessingJob, Project,
                          UrlImport, Video, YouTubePackage, get_db)
from app.services import perf
from app.services.assistant import editing, engine

router = APIRouter(tags=["assistant"])

MUSIC_TYPES = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
MUSIC_MAX_BYTES = 60 * 1024 * 1024


def _session(db: Session, sid: int) -> AssistantSession:
    s = db.get(AssistantSession, sid)
    if s is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return s


def _msg(m: AssistantMessage) -> dict:
    return {"id": m.id, "role": m.role, "text": m.text, "actions": m.actions or [],
            "created_at": m.created_at.isoformat() if m.created_at else None}


def _session_dict(db: Session, s: AssistantSession, with_messages: bool = True) -> dict:
    engine.sync(db, s)
    st = dict(s.state or {})
    project = db.get(Project, s.project_id) if s.project_id else None
    out = {
        "id": s.id, "project_id": s.project_id,
        "project_title": (project.source_title or project.name) if project else None,
        "mode": engine.session_mode(s), "active_clip_id": st.get("active_clip_id"),
        "pending": st.get("pending"), "music": st.get("music"), "import_id": st.get("import_id"),
    }
    if with_messages:
        rows = (db.query(AssistantMessage).filter(AssistantMessage.session_id == s.id)
                .order_by(AssistantMessage.id.desc()).limit(200).all())
        out["messages"] = [_msg(m) for m in reversed(rows)]
    return out


class NewSession(BaseModel):
    project_id: Optional[int] = None


@router.post("/sessions")
def create_session(body: NewSession, db: Session = Depends(get_db)):
    if body.project_id is not None and db.get(Project, body.project_id) is None:
        raise HTTPException(status_code=404, detail="Video not found")
    s = AssistantSession(project_id=body.project_id, state={})
    db.add(s)
    db.commit()
    db.refresh(s)
    return _session_dict(db, s)


@router.get("/sessions")
def find_session(project_id: Optional[int] = None, db: Session = Depends(get_db)):
    q = db.query(AssistantSession)
    if project_id is not None:
        q = q.filter(AssistantSession.project_id == project_id)
    s = q.order_by(AssistantSession.updated_at.desc(), AssistantSession.id.desc()).first()
    return _session_dict(db, s) if s else None


@router.get("/sessions/{sid}")
def get_session(sid: int, db: Session = Depends(get_db)):
    return _session_dict(db, _session(db, sid))


class SessionUpdate(BaseModel):
    project_id: Optional[int] = None
    active_clip_id: Optional[int] = None
    mode: Optional[str] = None


@router.put("/sessions/{sid}")
def update_session(sid: int, body: SessionUpdate, db: Session = Depends(get_db)):
    s = _session(db, sid)
    st = dict(s.state or {})
    if body.project_id is not None and body.project_id != s.project_id:
        if db.get(Project, body.project_id) is None:
            raise HTTPException(status_code=404, detail="Video not found")
        s.project_id = body.project_id
        st.pop("active_clip_id", None)
        st.pop("last_clip_ids", None)
        st.pop("pending", None)
    if body.active_clip_id is not None:
        c = db.get(Clip, body.active_clip_id)
        if c is None or c.project_id != s.project_id:
            raise HTTPException(status_code=400, detail="That clip isn't in this video")
        st["active_clip_id"] = c.id
    if body.mode is not None:
        if body.mode not in perf.PROCESSING_MODES:
            raise HTTPException(status_code=400, detail="Unknown processing mode")
        st["mode"] = body.mode
    s.state = st
    db.commit()
    return _session_dict(db, s, with_messages=False)


class MessageIn(BaseModel):
    text: str
    active_clip_id: Optional[int] = None


@router.post("/sessions/{sid}/messages")
def send_message(sid: int, body: MessageIn, db: Session = Depends(get_db)):
    # Sync def: FastAPI runs it in the thread pool (YouTube link checks do network I/O).
    s = _session(db, sid)
    try:
        m = engine.handle(db, s, body.text, body.active_clip_id)
    except engine.Problem as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"message": _msg(m), "session": _session_dict(db, s, with_messages=False)}


def _export_info(e: Optional[Export]) -> Optional[dict]:
    if e is None:
        return None
    ok = e.status == "completed" and bool(e.export_path) and os.path.isfile(e.export_path)
    return {"export_id": e.id, "status": e.status if (e.status != "completed" or ok) else "missing",
            "progress": e.progress, "message": e.message, "file_ok": ok,
            "file_name": os.path.basename(e.export_path) if ok else None,
            "size": os.path.getsize(e.export_path) if ok else None,
            "render_seconds": e.render_seconds,
            "url": f"/api/exports/{e.id}/download" if ok else None}


def _thumb_file(clip: Clip) -> Optional[str]:
    from app.services.studio import thumbnails as th
    spec = clip.thumbnail_spec or {}
    name = spec.get("_file")
    if not name:
        return None
    path = th.clip_dir(clip.id) / name
    return str(path) if path.is_file() else None


@router.get("/sessions/{sid}/activity")
def activity(sid: int, db: Session = Depends(get_db)):
    s = _session(db, sid)
    engine.sync(db, s)
    st = dict(s.state or {})
    out: dict = {"project_id": s.project_id, "clips": [], "jobs": [], "tasks": [], "packages": [], "import": None,
                 "mode": engine.session_mode(s)}
    if st.get("import_id"):
        imp = db.get(UrlImport, st["import_id"])
        if imp is not None:
            out["import"] = {"id": imp.id, "status": imp.status, "progress": imp.progress, "message": imp.message,
                             "project_id": imp.project_id}
    if not s.project_id:
        return out
    project = db.get(Project, s.project_id)
    out["project_title"] = (project.source_title or project.name) if project else None
    videos = db.query(Video).filter(Video.project_id == s.project_id).order_by(Video.id).all()
    out["videos"] = [{"id": v.id, "duration": v.duration, "stream_url": f"/api/media/videos/{v.id}"} for v in videos]
    clips = editing.ranked_clips(db, s.project_id)
    for rank, c in enumerate(clips, 1):
        thumb = _thumb_file(c) or (c.thumbnail_spec and "studio")
        out["clips"].append({
            "id": c.id, "rank": rank, "title": c.title, "start": c.start_time, "end": c.end_time,
            "duration": c.duration, "score": c.score, "status": c.status, "video_id": c.video_id,
            "plan": c.edit_settings or {}, "plan_text": editing.describe_plan(c),
            "captions": c.caption_settings or {}, "reframe_x": c.reframe_x,
            "export": _export_info(editing.latest_export(db, c.id)),
            "thumbnail_url": f"/api/assistant/clips/{c.id}/thumbnail.jpg?v={os.path.basename(thumb) if thumb != 'studio' else zlib.crc32(str(c.thumbnail_spec).encode())}" if thumb else None,
            "preview_thumb": f"/api/media/clips/{c.id}/thumbnail.jpg",
        })
    jobs = (db.query(ProcessingJob).filter(ProcessingJob.project_id == s.project_id)
            .order_by(ProcessingJob.id.desc()).limit(3).all())
    out["jobs"] = [{"id": j.id, "status": j.status, "progress": j.progress, "message": j.message,
                    "timings": j.timings, "options": j.options} for j in jobs]
    tasks = (db.query(AssistantTask).filter(AssistantTask.session_id == s.id)
             .order_by(AssistantTask.id.desc()).limit(10).all())
    out["tasks"] = [{"id": t.id, "kind": t.kind, "status": t.status, "progress": t.progress, "message": t.message,
                     "result": t.result} for t in tasks]
    ids = [c.id for c in clips] or [-1]
    pkgs = (db.query(YouTubePackage).filter(YouTubePackage.clip_id.in_(ids))
            .order_by(YouTubePackage.id.desc()).limit(20).all())
    out["packages"] = [{"id": p.id, "clip_id": p.clip_id, "status": p.status, "progress": p.progress,
                        "message": p.message} for p in pkgs]
    return out


@router.get("/sessions/{sid}/history")
def get_history(sid: int, db: Session = Depends(get_db)):
    _session(db, sid)
    return list(reversed(editing.history(db, sid, 500)))


def _run(db, s, action: str, params: dict) -> dict:
    a = {"action": action, "params": params, "targets": {"kind": "default"}, "pos": 0}
    db.add(AssistantMessage(session_id=s.id, role="user", text={"undo": "Undo", "restore": f"Restore version {params.get('n')}"}[action]))
    db.commit()
    try:
        r = engine.EXECUTORS[action](db, s, a, None)
    except engine.Problem as e:
        db.rollback()
        r = engine._result(action, "failed", str(e))
    m = AssistantMessage(session_id=s.id, role="assistant", text=r["summary"], actions=[r])
    db.add(m)
    db.commit()
    db.refresh(m)
    return {"message": _msg(m)}


@router.post("/sessions/{sid}/undo")
def undo(sid: int, db: Session = Depends(get_db)):
    return _run(db, _session(db, sid), "undo", {})


@router.post("/sessions/{sid}/restore/{n}")
def restore(sid: int, n: int, db: Session = Depends(get_db)):
    return _run(db, _session(db, sid), "restore", {"n": n})


@router.post("/sessions/{sid}/music")
async def upload_music(sid: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """A track the user owns or has a licence for.  Stored in ClipPilotData/music."""
    s = _session(db, sid)
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in MUSIC_TYPES:
        raise HTTPException(status_code=400, detail="Use an MP3, WAV, M4A, AAC, OGG or FLAC file")
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    path = MUSIC_DIR / name
    size = 0
    with open(path, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MUSIC_MAX_BYTES:
                f.close()
                path.unlink(missing_ok=True)
                raise HTTPException(status_code=400, detail="Music files can be up to 60 MB")
            f.write(chunk)
    from app.services.video.service import FFmpegError, probe_video
    try:
        info = await run_in_threadpool(probe_video, str(path))
        if not info.get("has_audio"):
            raise FFmpegError("no audio stream")
    except Exception:
        path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="That file doesn't contain readable audio")
    st = dict(s.state or {})
    st["music"] = {"upload": name, "name": os.path.basename(file.filename or name)[:120],
                   "duration": info.get("duration")}
    s.state = st
    db.commit()
    return st["music"]


@router.delete("/sessions/{sid}/music")
def remove_music(sid: int, db: Session = Depends(get_db)):
    """Forget the track for new edits (the file stays: earlier renders may use it)."""
    s = _session(db, sid)
    st = dict(s.state or {})
    st.pop("music", None)
    s.state = st
    db.commit()
    return {"ok": True}


@router.get("/clips/{clip_id}/thumbnail.jpg")
def clip_thumbnail(clip_id: int, download: bool = False, db: Session = Depends(get_db)):
    """The clip's current thumbnail design as a 1280x720 JPEG.  Designs saved
    in Creator Studio are rendered once into the clip's studio folder."""
    clip = db.get(Clip, clip_id)
    if clip is None or not clip.thumbnail_spec:
        raise HTTPException(status_code=404, detail="No thumbnail yet")
    path = _thumb_file(clip)
    if not path:
        from app.services.assistant.tasks import render_and_save, thumb_file_for
        path = thumb_file_for(clip.id, clip.thumbnail_spec)
        if not os.path.isfile(path):
            try:
                render_and_save(clip, clip.thumbnail_spec)
            except Exception as e:
                raise HTTPException(status_code=500, detail=f"Couldn't render the thumbnail: {str(e)[:200]}")
    return FileResponse(path, media_type="image/jpeg",
                        filename=f"thumbnail_clip_{clip_id}.jpg" if download else None)


@router.get("/capabilities")
def capabilities():
    return {
        "interpreter": "local rules (no cloud AI, no cost, works offline)",
        "modes": {k: {"label": v["label"], "note": v["note"]} for k, v in perf.PROCESSING_MODES.items()},
        "presets": {k: v["label"] for k, v in engine.PRESETS.items()},
        "help": engine.HELP,
        "examples": ["Find 15 interesting clips", "Make all clips vertical", "Add animated captions",
                     "Create thumbnails for every clip", "Give me the best 5 clips first and continue the rest",
                     "Make this look like a professional podcast clip", "Shorten clip 2 to 30 seconds",
                     "Change the thumbnail text to SECRET TO SPEED", "Undo", "Prepare clips 1-3 for YouTube"],
        "not_available": [
            "Direct publishing to YouTube (no authorised YouTube API connection) — packages are prepared for you to upload",
            "A bundled music library — only tracks you add",
            "Transitions other than fade in/out",
            "Free-form conversation: instructions outside the supported actions are reported as not understood",
        ],
    }
