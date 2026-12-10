"""Export gallery API: every project and its clips, with their real assets.

GET  /api/gallery                       projects + clips (search, status filter, sort, optional paging)
PUT  /api/gallery/clips/{id}/hashtags   edit a clip's saved hashtags
POST /api/gallery/export                render several clips (any projects) with the saved settings
POST /api/gallery/thumbnails            make thumbnails for clips that have none (queued task)
GET  /api/gallery/zip                   download assets as one .zip (selected clips / a project / all finished)

Nothing here invents content: thumbnails are the clip's own saved design,
hashtags/titles/descriptions are what was saved for that clip (Creator
Studio selection first, then the clip's metadata).  A clip without them
says so.  Paging is off unless `limit` is given, so no project is hidden.
"""

import os
import shutil
import tempfile
import zipfile
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.config import MIN_FREE_BYTES, TEMP_DIR
from app.database import Clip, Export, ProcessingJob, Project, Video, YouTubePackage, get_db

router = APIRouter(tags=["gallery"])

ACTIVE = ("pending", "processing")
JOB_ACTIVE = ("pending", "transcribing", "analysing")
STATUSES = ("all", "completed", "processing", "failed", "ready")


# ---------------------------------------------------------------- saved assets

def clip_text_assets(clip: Clip) -> Dict[str, Any]:
    """Title / description / hashtags as saved for this clip, and where they came from."""
    sel = ((clip.studio or {}).get("selected") or {})
    meta = clip.social_metadata or {}
    if sel.get("hashtags"):
        tags, src = list(sel["hashtags"]), "creator_studio"
    elif meta.get("hashtags"):
        tags, src = list(meta["hashtags"]), "clip_metadata"
    else:
        tags, src = [], None
    description = sel.get("description") or meta.get("description") or ""
    title = clip.title or sel.get("title_shorts") or ""
    return {"title": title, "description": description, "hashtags": tags, "hashtag_source": src,
            "youtube_title": sel.get("title_shorts") or sel.get("title_long") or None}


def thumbnail_file(clip: Clip) -> Optional[str]:
    """Path of the clip's rendered thumbnail design, if it has one on disk."""
    spec = clip.thumbnail_spec or {}
    if not spec:
        return None
    from app.services.assistant.tasks import thumb_file_for
    from app.services.studio import thumbnails as th
    if spec.get("_file") and (th.clip_dir(clip.id) / spec["_file"]).is_file():
        return str(th.clip_dir(clip.id) / spec["_file"])
    p = thumb_file_for(clip.id, spec)
    return p if os.path.isfile(p) else None


def _files(exports: List[Export]) -> List[Dict[str, Any]]:
    seen, out = set(), []
    for e in exports:
        if e.status != "completed" or not e.export_path:
            continue
        key = os.path.normcase(e.export_path)
        if key in seen:
            continue
        seen.add(key)
        ok = os.path.isfile(e.export_path)
        out.append({"export_id": e.id, "file_name": os.path.basename(e.export_path), "file_exists": ok,
                    "size": os.path.getsize(e.export_path) if ok else None,
                    "url": f"/api/exports/{e.id}/download" if ok else None,
                    "created_at": e.completed_at.isoformat() if e.completed_at else None})
    return out


def clip_status(latest: Optional[Export], files: List[Dict[str, Any]], pkg_active: bool) -> str:
    if (latest is not None and latest.status in ACTIVE) or pkg_active:
        return "processing"
    if latest is not None and latest.status == "failed" and not any(f["file_exists"] for f in files):
        return "failed"
    if any(f["file_exists"] for f in files):
        return "completed"
    return "ready"


def clip_card(db, clip: Clip, exports: List[Export], pkgs: List[YouTubePackage]) -> Dict[str, Any]:
    files = _files(exports)
    latest = exports[0] if exports else None
    pkg_active = any(p.status in ACTIVE for p in pkgs)
    status = clip_status(latest, files, pkg_active)
    thumb = thumbnail_file(clip)
    has_design = bool(clip.thumbnail_spec)
    done_pkg = next((p for p in pkgs if p.status == "completed" and p.folder and os.path.isdir(p.folder)), None)
    return {
        "id": clip.id, "project_id": clip.project_id, "status": status, "review_status": clip.status,
        "start": clip.start_time, "end": clip.end_time, "duration": clip.duration, "score": clip.score,
        "created_at": clip.created_at.isoformat() if clip.created_at else None,
        **clip_text_assets(clip),
        "thumbnail_url": (f"/api/assistant/clips/{clip.id}/thumbnail.jpg?v={os.path.basename(thumb)}" if thumb else
                          f"/api/assistant/clips/{clip.id}/thumbnail.jpg" if has_design else None),
        "frame_url": f"/api/media/clips/{clip.id}/thumbnail.jpg",
        "files": files,
        "latest_export": ({"export_id": latest.id, "status": latest.status, "progress": latest.progress,
                           "message": latest.message} if latest else None),
        "package": ({"id": done_pkg.id, "zip_url": f"/api/studio/packages/{done_pkg.id}/zip"} if done_pkg else None),
        "package_active": pkg_active,
    }


def _matches(q: str, project: Project, card: Dict[str, Any]) -> bool:
    hay = " ".join([project.name or "", project.source_title or "", card["title"] or "", card["description"] or "",
                    " ".join(card["hashtags"])]).lower()
    return all(w in hay for w in q.lower().split())


@router.get("")
def gallery(q: Optional[str] = None, status: str = "all", sort: str = "newest",
            project_id: Optional[int] = None, limit: Optional[int] = Query(None, ge=1, le=500),
            offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    if status not in STATUSES:
        raise HTTPException(status_code=400, detail=f"status must be one of {', '.join(STATUSES)}")
    pq = db.query(Project)
    if project_id is not None:
        pq = pq.filter(Project.id == project_id)
    pq = pq.order_by(Project.created_at.asc() if sort == "oldest" else Project.created_at.desc(),
                     Project.id.asc() if sort == "oldest" else Project.id.desc())
    projects = pq.all()                                   # every project; no silent cap

    pids = [p.id for p in projects] or [-1]
    clips = db.query(Clip).filter(Clip.project_id.in_(pids), Clip.status != "rejected").all()
    cids = [c.id for c in clips] or [-1]
    exports: Dict[int, List[Export]] = {}
    for e in db.query(Export).filter(Export.clip_id.in_(cids)).order_by(Export.id.desc()):
        exports.setdefault(e.clip_id, []).append(e)
    pkgs: Dict[int, List[YouTubePackage]] = {}
    for p in db.query(YouTubePackage).filter(YouTubePackage.clip_id.in_(cids)).order_by(YouTubePackage.id.desc()):
        pkgs.setdefault(p.clip_id, []).append(p)
    jobs: Dict[int, ProcessingJob] = {}
    for j in db.query(ProcessingJob).filter(ProcessingJob.project_id.in_(pids)).order_by(ProcessingJob.id.desc()):
        jobs.setdefault(j.project_id, j)
    by_project: Dict[int, List[Clip]] = {}
    for c in clips:
        by_project.setdefault(c.project_id, []).append(c)

    counts = {k: 0 for k in STATUSES}
    out = []
    for p in projects:
        cards = [clip_card(db, c, exports.get(c.id, []), pkgs.get(c.id, []))
                 for c in sorted(by_project.get(p.id, []), key=lambda c: (-(c.score or 0), c.start_time))]
        if q:
            title_hit = _matches(q, p, {"title": "", "description": "", "hashtags": []})
            cards = cards if title_hit else [c for c in cards if _matches(q, p, c)]
            if not title_hit and not cards:
                continue
        job = jobs.get(p.id)
        analysing = job is not None and job.status in JOB_ACTIVE
        analysis_failed = (job is not None and job.status == "failed") or p.status == "failed"
        for c in cards:
            counts[c["status"]] += 1
        counts["all"] += len(cards)
        if status == "all":
            shown = cards
        else:
            shown = [c for c in cards if c["status"] == status]
            if not shown and not ((status == "processing" and analysing) or (status == "failed" and analysis_failed and not cards)):
                continue
        video = db.query(Video).filter(Video.project_id == p.id).order_by(Video.id).first()
        out.append({
            "id": p.id, "name": p.name, "title": p.source_title or p.name, "status": p.status,
            "source_url": p.source_url, "created_at": p.created_at.isoformat() if p.created_at else None,
            "video_thumbnail_url": f"/api/media/videos/{video.id}/thumbnail.jpg" if video else None,
            "analysis": ({"status": job.status, "progress": job.progress, "message": job.message} if job else None),
            "clip_total": len(by_project.get(p.id, [])),
            "clips": shown,
        })
    total = len(out)
    page = out[offset: offset + limit] if limit else out[offset:]
    return {"total_projects": total, "offset": offset, "limit": limit, "counts": counts,
            "all_projects": len(projects), "projects": page}


# ---------------------------------------------------------------- hashtags

class Hashtags(BaseModel):
    hashtags: List[str]


@router.put("/clips/{clip_id}/hashtags")
def save_hashtags(clip_id: int, body: Hashtags, db: Session = Depends(get_db)):
    """Saves to the same place the clip's hashtags are read from (Creator
    Studio selection and/or clip metadata), so every screen shows the same list."""
    from app.services.studio.package import clean_hashtags
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise HTTPException(status_code=404, detail="Clip not found")
    tags = clean_hashtags([t.strip() for t in body.hashtags if t and t.strip()])
    sel = dict((clip.studio or {}).get("selected") or {})
    if sel or not clip.social_metadata:
        state = dict(clip.studio or {})
        sel["hashtags"] = tags
        state["selected"] = sel
        clip.studio = state
    if clip.social_metadata is not None:
        meta = dict(clip.social_metadata)
        meta["hashtags"] = tags
        meta["edited"] = True
        clip.social_metadata = meta
    db.commit()
    db.refresh(clip)
    saved = clip_text_assets(clip)["hashtags"]
    if saved != tags:
        raise HTTPException(status_code=500, detail="The hashtags didn't save correctly")
    return {"clip_id": clip.id, "hashtags": saved}


# ---------------------------------------------------------------- bulk actions

class ClipIds(BaseModel):
    clip_ids: List[int]
    style: Optional[str] = None


def _clips(db, ids: List[int]) -> List[Clip]:
    if not ids:
        raise HTTPException(status_code=400, detail="Choose at least one clip")
    if len(ids) > 200:
        raise HTTPException(status_code=400, detail="At most 200 clips at once")
    rows = db.query(Clip).filter(Clip.id.in_(ids)).all()
    if len(rows) != len(set(ids)):
        raise HTTPException(status_code=404, detail="Some of those clips no longer exist")
    return rows


@router.post("/export")
def export_clips(body: ClipIds, db: Session = Depends(get_db)):
    """Queue a render per clip with each clip's saved settings (clips edited in
    the assistant use their edit plan).  Clips already rendering are skipped."""
    from app.api.exports import _queue_export, _running_export, export_to_dict
    from app.services.assistant.editing import export_options
    if shutil.disk_usage(str(TEMP_DIR.parent)).free < MIN_FREE_BYTES:
        raise HTTPException(status_code=507, detail="Not enough free space on D: (keep at least 1 GB free).")
    queued, skipped = [], []
    for c in sorted(_clips(db, body.clip_ids), key=lambda c: body.clip_ids.index(c.id)):
        if _running_export(db, c.id):
            skipped.append({"clip_id": c.id, "reason": "Already exporting"})
            continue
        opts = export_options(c) if c.edit_settings else {}
        if c.edit_settings:
            opts["from_plan"] = True
        e = _queue_export(db, c, opts)
        queued.append({**export_to_dict(e), "clip_title": c.title})
    return {"queued": queued, "skipped": skipped}


@router.post("/thumbnails")
def make_thumbnails(body: ClipIds, db: Session = Depends(get_db)):
    """Thumbnails from each clip's best real frame and its spoken words (queued)."""
    from app.services.assistant.delivery import queue_task
    clips = _clips(db, body.clip_ids)
    style = body.style if body.style in ("bold", "clean", "educational", "podcast", "entertainment", "reaction") else "bold"
    t = queue_task(db, None, "thumbnails", {"clip_ids": [c.id for c in clips], "op": "create", "style": style,
                                            "label": "Thumbnails (Exports page)"})
    return {"task_id": t.id, "status": t.status}


@router.get("/tasks/{task_id}")
def task_status(task_id: int, db: Session = Depends(get_db)):
    from app.database import AssistantTask
    t = db.get(AssistantTask, task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return {"task_id": t.id, "status": t.status, "progress": t.progress, "message": t.message, "result": t.result}


def _safe(name: str, limit: int = 60) -> str:
    keep = "".join(ch if ch.isalnum() or ch in " -_" else " " for ch in (name or ""))
    return "_".join(keep.split())[:limit] or "clip"


def _clip_assets(db, clip: Clip, videos_only: bool) -> List[tuple]:
    """(path on disk or None, name in zip, text content or None) for one clip."""
    folder = f"{clip.id}_{_safe(clip.title or 'clip', 40)}"
    items = []
    exports = db.query(Export).filter(Export.clip_id == clip.id).order_by(Export.id.desc()).all()
    for f in _files(exports):
        if not f["file_exists"]:
            continue
        path = next(e.export_path for e in exports if e.id == f["export_id"])
        items.append((path, f"{folder}/{f['file_name']}", None))
        if not videos_only:
            for ext in (".srt", ".vtt", ".txt"):
                side = os.path.splitext(path)[0] + ext
                if os.path.isfile(side):
                    items.append((side, f"{folder}/{os.path.basename(side)}", None))
    if not videos_only:
        thumb = thumbnail_file(clip)
        if thumb:
            items.append((thumb, f"{folder}/thumbnail.jpg", None))
        a = clip_text_assets(clip)
        if a["title"] or a["description"] or a["hashtags"]:
            text = (f"Title: {a['youtube_title'] or a['title']}\n\nDescription:\n{a['description'] or '(none saved)'}\n\n"
                    f"Hashtags: {' '.join(a['hashtags']) or '(none saved)'}\n")
            items.append((None, f"{folder}/title_description_hashtags.txt", text))
    return items


def zip_items(db, clip_ids: Optional[str] = None, project_id: Optional[int] = None, completed: bool = False,
              videos_only: bool = False):
    """(zip name, [(path on disk or None, name in zip, text or None)]) for the
    files that already exist. Raises 400/404 like the download routes."""
    if clip_ids:
        try:
            ids = [int(x) for x in str(clip_ids).split(",") if x.strip()]
        except ValueError:
            raise HTTPException(status_code=400, detail="clip_ids must be comma-separated numbers")
        clips = _clips(db, ids)
        label = f"clipPilot_{len(clips)}_clips"
    elif project_id is not None:
        p = db.get(Project, project_id)
        if p is None:
            raise HTTPException(status_code=404, detail="Project not found")
        clips = db.query(Clip).filter(Clip.project_id == project_id, Clip.status != "rejected").all()
        label = _safe(p.source_title or p.name)
    elif completed:
        done = {e.clip_id for e in db.query(Export).filter(Export.status == "completed")}
        clips = db.query(Clip).filter(Clip.id.in_(done or {-1}), Clip.status != "rejected").all()
        label = "clipPilot_finished_clips"
    else:
        raise HTTPException(status_code=400, detail="Choose clips, a project, or completed=true")
    items = []
    for c in clips:
        items += _clip_assets(db, c, videos_only)
    if not any(path for path, _n, _t in items) and not any(t for _p, _n, t in items):
        raise HTTPException(status_code=404, detail="Nothing to download yet: export the clips first.")
    return label, items


def server_mode_zip_refused() -> None:
    """On a shared server a big .zip is built in the background queue
    (POST /api/gallery/zip-jobs) instead of inside a web request."""
    from app import config
    if config.AUTH_ENABLED:
        raise HTTPException(status_code=409, detail="On this server, .zip downloads are prepared in the background: "
                                                    "use the download button in the app (POST /api/gallery/zip-jobs).")


@router.get("/zip")
def download_zip(clip_ids: Optional[str] = None, project_id: Optional[int] = None, completed: bool = False,
                 videos_only: bool = False, db: Session = Depends(get_db)):
    """One .zip of files that already exist (nothing is rendered here):
    clip_ids=1,2,3 | project_id=N (all its clips) | completed=true (every clip with a finished MP4).
    Built in ClipPilotData/temp and deleted after sending. Desktop mode only."""
    server_mode_zip_refused()
    label, items = zip_items(db, clip_ids, project_id, completed, videos_only)
    size = sum(os.path.getsize(p) for p, _n, _t in items if p)
    if shutil.disk_usage(str(TEMP_DIR)).free - size < MIN_FREE_BYTES:
        raise HTTPException(status_code=507, detail="Not enough free space on D: to build the zip.")
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="gallery_", suffix=".zip", dir=str(TEMP_DIR))
    os.close(fd)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:      # MP4/JPG are already compressed
        for path, name, text in items:
            if path:
                z.write(path, arcname=name)
            else:
                z.writestr(name, text)
    return FileResponse(tmp, filename=f"{label}.zip", media_type="application/zip",
                        background=BackgroundTask(lambda: os.path.exists(tmp) and os.remove(tmp)))


# ---------------------------------------------------------------- background .zip (server mode)

class ZipRequest(BaseModel):
    clip_ids: Optional[List[int]] = None
    project_id: Optional[int] = None
    completed: bool = False
    videos_only: bool = False
    package_id: Optional[int] = None


@router.post("/zip-jobs")
def create_zip_job(body: ZipRequest, db: Session = Depends(get_db)):
    """Queue a .zip of finished files; poll GET /zip-jobs/{id}, then download."""
    from app.services import zips
    spec = {k: v for k, v in body.model_dump().items() if v not in (None, False)}
    if "clip_ids" in spec:
        spec["clip_ids"] = ",".join(str(i) for i in spec["clip_ids"])
    return zips.queue_zip(db, spec)


@router.get("/zip-jobs")
def list_zip_jobs(db: Session = Depends(get_db)):
    from app.services import zips
    zips.remove_expired()
    return {"jobs": zips.latest_jobs(db)}


@router.get("/zip-jobs/{zip_id}")
def get_zip_job(zip_id: int, db: Session = Depends(get_db)):
    from app.database import ZipJob
    from app.services import zips
    z = db.get(ZipJob, zip_id)
    if z is None:
        raise HTTPException(status_code=404, detail="Download not found")
    return zips.zip_to_dict(z)


@router.post("/zip-jobs/{zip_id}/cancel")
def cancel_zip_job(zip_id: int, db: Session = Depends(get_db)):
    from app.database import ZipJob
    from app.services import zips
    from app.utils.job_manager import light_manager
    z = db.get(ZipJob, zip_id)
    if z is None:
        raise HTTPException(status_code=404, detail="Download not found")
    if z.status in ("pending", "processing"):
        light_manager.cancel("zip", z.id)
    return zips.zip_to_dict(z)


@router.get("/zip-jobs/{zip_id}/download")
def download_zip_job(zip_id: int, db: Session = Depends(get_db)):
    from app.services import zips
    path, name = zips.file_for_download(db, zip_id)
    return FileResponse(path, filename=name, media_type="application/zip")
