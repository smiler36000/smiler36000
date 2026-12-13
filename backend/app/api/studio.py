"""Creator Studio API: analysis, titles & SEO, thumbnails, framing and the
"Prepare for YouTube" package.  Everything runs locally; nothing is
published to YouTube (no YouTube API is configured)."""

import io
import json
import os
import tempfile
import zipfile
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.config import TEMP_DIR
from app.database import Clip, Video, YouTubePackage, get_db
from app.services.media_source import MediaUnavailable
from app.services.studio import package as pk
from app.services.studio import thumbnails as th
from app.utils.job_manager import job_manager

router = APIRouter(tags=["studio"])


def _clip(db: Session, clip_id: int):
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise HTTPException(status_code=404, detail="Clip not found")
    video = db.get(Video, clip.video_id)
    if video is None:
        raise HTTPException(status_code=404, detail="Source video missing")
    return clip, video


def _pkg_dict(p: YouTubePackage) -> dict:
    return {
        "id": p.id, "clip_id": p.clip_id, "status": p.status, "progress": p.progress, "message": p.message,
        "preset": p.preset, "folder": p.folder, "files": p.files or {},
        "folder_exists": bool(p.folder and os.path.isdir(p.folder)),
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "completed_at": p.completed_at.isoformat() if p.completed_at else None,
    }


def _thumb_error(e: Exception):
    if isinstance(e, MediaUnavailable):
        return HTTPException(status_code=409, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------- overview

@router.get("/options")
def studio_options():
    from app.services.video.subtitles import CAPTION_STYLES, FONTS as CAPTION_FONTS, OUTLINES, POSITIONS, SIZES
    return {
        "thumbnail_styles": th.STYLES,
        "thumbnail_fonts": th.available_fonts(),
        "thumbnail_size": [th.W, th.H],
        "presets": {k: {"label": v["label"], "aspect": v["aspect"], "size": list(v["size"])} for k, v in pk.PRESETS.items()},
        "caption_styles": {k: v["label"] for k, v in CAPTION_STYLES.items()},
        "caption_fonts": CAPTION_FONTS,
        "caption_positions": list(POSITIONS),
        "caption_sizes": list(SIZES),
        "caption_outlines": list(OUTLINES),
        "framing_modes": ["auto", "center", "follow", "split", "manual"],
        "publishing": _publishing_info(),
    }


def _publishing_info() -> dict:
    from app.services.youtube import google
    if google.configured():
        return {"available": True, "page": "/publish",
                "note": "Publish finished clips to your YouTube channel from the Publish page."}
    return {"available": False, "page": "/publish",
            "note": "Direct publishing needs a Google OAuth client (see YOUTUBE_STUDIO.md). Until then, "
                    "ClipPilot prepares a folder for you to upload manually."}


@router.get("/clips/{clip_id}")
def studio_state(clip_id: int, db: Session = Depends(get_db)):
    clip, _video = _clip(db, clip_id)
    latest = (db.query(YouTubePackage).filter(YouTubePackage.clip_id == clip.id)
              .order_by(YouTubePackage.id.desc()).first())
    return {
        "clip": {"id": clip.id, "project_id": clip.project_id, "title": clip.title, "start": clip.start_time,
                 "end": clip.end_time, "duration": clip.end_time - clip.start_time, "score": clip.score},
        "studio": clip.studio or {},
        "thumbnail_spec": clip.thumbnail_spec,
        "reframe_x": clip.reframe_x,
        "source": pk.source_info(db, clip),
        "latest_package": _pkg_dict(latest) if latest else None,
    }


@router.post("/clips/{clip_id}/analyse")
async def analyse_clip(clip_id: int, db: Session = Depends(get_db)):
    clip, _video = _clip(db, clip_id)
    try:
        await run_in_threadpool(pk.run_analysis, db, clip)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return studio_state(clip_id, db)


class Selection(BaseModel):
    title_shorts: Optional[str] = None
    title_long: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    hashtags: Optional[List[str]] = None
    thumbnail_text: Optional[str] = None
    apply_title: bool = False   # also rename the clip itself


@router.put("/clips/{clip_id}/seo")
def save_seo(clip_id: int, body: Selection, db: Session = Depends(get_db)):
    clip, _video = _clip(db, clip_id)
    pk.save_selection(db, clip, body.model_dump(exclude={"apply_title"}))
    if body.apply_title:
        new = (body.title_shorts or body.title_long or "").strip()
        if new:
            clip.title = new[:255]
            clip.user_edited = True
            db.commit()
    return studio_state(clip_id, db)


# ---------------------------------------------------------------- frames

def _frame_url(clip_id: int, name: str) -> str:
    return f"/api/studio/clips/{clip_id}/frames/{name}"


@router.get("/clips/{clip_id}/frames")
async def frames(clip_id: int, count: int = 8, db: Session = Depends(get_db)):
    clip, video = _clip(db, clip_id)
    try:
        cands = await run_in_threadpool(th.candidate_frames, db, clip, video, max(2, min(count, 12)))
    except (th.ThumbnailError, MediaUnavailable) as e:
        raise _thumb_error(e)
    best = max(cands, key=lambda c: c["score"])["file"] if cands else None
    return {"frames": [{**c, "url": _frame_url(clip.id, c["file"]), "best": c["file"] == best,
                        "rel_time": round(c["time"] - clip.start_time, 2)} for c in cands]}


@router.post("/clips/{clip_id}/frames")
async def frame_at(clip_id: int, t: float, db: Session = Depends(get_db)):
    """A frame at clip-relative time t (manual frame selection)."""
    clip, video = _clip(db, clip_id)
    try:
        p = await run_in_threadpool(th.ensure_frame, db, clip, video, clip.start_time + t)
        info = await run_in_threadpool(th.score_frame, p)
    except (th.ThumbnailError, MediaUnavailable) as e:
        raise _thumb_error(e)
    return {"file": p.name, "url": _frame_url(clip.id, p.name), "rel_time": round(t, 2), **info}


@router.get("/clips/{clip_id}/frames/{name}")
def frame_file(clip_id: int, name: str, db: Session = Depends(get_db)):
    if db.get(Clip, clip_id) is None:          # 404 unless it's the user's clip
        raise HTTPException(status_code=404, detail="Unknown frame")
    try:
        p = th.frame_path(clip_id, name)
    except th.ThumbnailError:
        raise HTTPException(status_code=404, detail="Unknown frame")
    if not p.is_file():
        raise HTTPException(status_code=404, detail="Frame not found")
    return FileResponse(p, media_type="image/jpeg")


# ---------------------------------------------------------------- thumbnails

class AutoThumb(BaseModel):
    style: Literal["bold", "clean", "educational", "podcast", "entertainment", "reaction"] = "bold"
    text: Optional[str] = None
    frame: Optional[str] = None


@router.post("/clips/{clip_id}/thumbnail/auto")
async def auto_thumbnail(clip_id: int, body: AutoThumb, db: Session = Depends(get_db)):
    clip, video = _clip(db, clip_id)
    try:
        spec = await run_in_threadpool(pk.auto_thumbnail_spec, db, clip, video, body.style, body.text, body.frame)
    except (th.ThumbnailError, MediaUnavailable) as e:
        raise _thumb_error(e)
    return {"spec": spec}


class ThumbSpec(BaseModel):
    spec: dict
    format: Literal["jpg", "png"] = "jpg"


@router.post("/clips/{clip_id}/thumbnail/preview")
async def thumbnail_preview(clip_id: int, body: ThumbSpec, db: Session = Depends(get_db)):
    """The exact render the export will produce, as JPEG; warnings in a header."""
    _clip(db, clip_id)
    try:
        img, warnings = await run_in_threadpool(th.render, body.spec, clip_id, True)
    except (th.ThumbnailError, OSError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    data, mime = th.encode(img, "jpg", quality=82)
    return Response(data, media_type=mime, headers={"X-Thumbnail-Warnings": json.dumps(warnings),
                                                   "Cache-Control": "no-store"})


@router.put("/clips/{clip_id}/thumbnail")
def save_thumbnail(clip_id: int, body: ThumbSpec, db: Session = Depends(get_db)):
    clip, _video = _clip(db, clip_id)
    spec = dict(body.spec)
    spec["format"] = body.format
    clip.thumbnail_spec = spec
    db.commit()
    return {"saved": True}


@router.post("/clips/{clip_id}/thumbnail/export")
async def export_thumbnail(clip_id: int, body: ThumbSpec, db: Session = Depends(get_db)):
    """Download the 1280×720 thumbnail (also kept in ClipPilotData/thumbnails/studio)."""
    clip, _video = _clip(db, clip_id)
    try:
        data, mime, warnings = await run_in_threadpool(pk.thumbnail_bytes, body.spec, clip_id, body.format)
    except (th.ThumbnailError, OSError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    d = th.clip_dir(clip_id)
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"thumbnail.{body.format}"
    tmp = out.with_suffix(".part")
    tmp.write_bytes(data)
    os.replace(tmp, out)
    clip.thumbnail_spec = {**body.spec, "format": body.format}
    db.commit()
    name = f"clip_{clip_id}_thumbnail.{body.format}"
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Thumbnail-Warnings": json.dumps(warnings), "X-Saved-To": str(out)})


@router.post("/uploads")
async def upload_image(file: UploadFile = File(...)):
    data = await file.read(th.MAX_UPLOAD_BYTES + 1)
    try:
        upload_id = await run_in_threadpool(th.save_upload, data)
    except th.ThumbnailError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"id": upload_id, "url": f"/api/studio/uploads/{upload_id}"}


@router.get("/uploads/{upload_id}")
def upload_file(upload_id: str):
    try:
        p = th.upload_path(upload_id)
    except th.ThumbnailError:
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(p, media_type="image/png")


# ---------------------------------------------------------------- framing

class Framing(BaseModel):
    reframe_x: Optional[float] = None   # None = back to centre


@router.get("/clips/{clip_id}/framing")
async def framing_info(clip_id: int, db: Session = Depends(get_db)):
    """Source size and how much of the width each preset keeps, plus a frame
    to draw the crop window on (the editor shows it before you export)."""
    from app.services.reframing import _crop_frac, source_size
    clip, video = _clip(db, clip_id)
    try:
        w, h = await run_in_threadpool(source_size, db, clip, video)
        mid = (clip.end_time - clip.start_time) / 2
        p = await run_in_threadpool(th.ensure_frame, db, clip, video, clip.start_time + mid)
    except (th.ThumbnailError, MediaUnavailable) as e:
        raise _thumb_error(e)
    crops = {k: round(_crop_frac(v["aspect"], w, h), 4) if w and h else 1.0 for k, v in pk.PRESETS.items()}
    return {"src": [w, h], "reframe_x": clip.reframe_x, "crop_fraction": crops,
            "frame_url": _frame_url(clip.id, p.name)}


@router.put("/clips/{clip_id}/framing")
def save_framing(clip_id: int, body: Framing, db: Session = Depends(get_db)):
    clip, _video = _clip(db, clip_id)
    clip.reframe_x = None if body.reframe_x is None else max(0.0, min(1.0, float(body.reframe_x)))
    db.commit()
    return {"reframe_x": clip.reframe_x}


# ---------------------------------------------------------------- YouTube package

class PackageRequest(BaseModel):
    preset: Literal["shorts", "standard", "square"] = "shorts"
    burn_captions: bool = True
    captions: Optional[dict] = None
    reframe: Optional[Literal["auto", "center", "follow", "split", "manual"]] = None
    tighten: Optional[dict] = None
    normalize_audio: bool = True
    quality: Literal["low", "medium", "high"] = "high"
    thumbnail_style: Literal["bold", "clean", "educational", "podcast", "entertainment", "reaction"] = "bold"


@router.post("/clips/{clip_id}/package")
def create_package(clip_id: int, body: PackageRequest, db: Session = Depends(get_db)):
    import shutil as _sh
    from app.config import EXPORTS_DIR, MIN_FREE_BYTES
    clip, _video = _clip(db, clip_id)
    running = (db.query(YouTubePackage).filter(YouTubePackage.clip_id == clip.id,
                                               YouTubePackage.status.in_(["pending", "processing"])).first())
    if running:
        raise HTTPException(status_code=409, detail="A YouTube package for this clip is already being prepared.")
    if _sh.disk_usage(str(EXPORTS_DIR.parent)).free < MIN_FREE_BYTES:
        raise HTTPException(status_code=507, detail="Not enough free space on D: (keep at least 1 GB free).")
    pkg = YouTubePackage(clip_id=clip.id, status="pending", progress=0, message="Waiting in queue",
                         preset=body.preset, options=body.model_dump(exclude={"preset"}))
    db.add(pkg)
    db.commit()
    db.refresh(pkg)
    job_manager.submit("youtube_package", pkg.id)
    return _pkg_dict(pkg)


@router.get("/clips/{clip_id}/packages")
def list_packages(clip_id: int, db: Session = Depends(get_db)):
    if db.get(Clip, clip_id) is None:
        raise HTTPException(status_code=404, detail="Clip not found")
    rows = (db.query(YouTubePackage).filter(YouTubePackage.clip_id == clip_id)
            .order_by(YouTubePackage.id.desc()).limit(20).all())
    return {"packages": [_pkg_dict(p) for p in rows]}


def _package(db: Session, package_id: int) -> YouTubePackage:
    p = db.get(YouTubePackage, package_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Package not found")
    return p


@router.get("/packages/{package_id}")
def get_package(package_id: int, db: Session = Depends(get_db)):
    return _pkg_dict(_package(db, package_id))


@router.post("/packages/{package_id}/cancel")
def cancel_package(package_id: int, db: Session = Depends(get_db)):
    p = _package(db, package_id)
    if p.status not in ("pending", "processing"):
        raise HTTPException(status_code=409, detail="This package isn't running.")
    job_manager.cancel("youtube_package", p.id)
    return {"cancelling": True}


def _package_file(p: YouTubePackage, name: str) -> str:
    if not p.folder or not os.path.isdir(p.folder):
        raise HTTPException(status_code=404, detail="The package folder no longer exists.")
    path = os.path.realpath(os.path.join(p.folder, name))
    if os.path.dirname(path) != os.path.realpath(p.folder) or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found")
    return path


@router.get("/packages/{package_id}/files/{name}")
def package_file(package_id: int, name: str, download: bool = False, db: Session = Depends(get_db)):
    path = _package_file(_package(db, package_id), name)
    return FileResponse(path, filename=name if download else None)


@router.get("/packages/{package_id}/zip")
def package_zip(package_id: int, db: Session = Depends(get_db)):
    """The whole folder as one .zip (built in ClipPilotData/temp, deleted after sending). Desktop mode only."""
    from app.api.gallery import server_mode_zip_refused
    server_mode_zip_refused()
    p = _package(db, package_id)
    if p.status != "completed" or not p.folder or not os.path.isdir(p.folder):
        raise HTTPException(status_code=409, detail="The package isn't ready.")
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="ytpkg_", suffix=".zip", dir=str(TEMP_DIR))
    os.close(fd)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as z:   # MP4/JPG are already compressed
        for name in sorted(os.listdir(p.folder)):
            full = os.path.join(p.folder, name)
            if os.path.isfile(full):
                z.write(full, arcname=name)
    name = os.path.basename(p.folder) + ".zip"
    return FileResponse(tmp, filename=name, media_type="application/zip",
                        background=BackgroundTask(lambda: os.path.exists(tmp) and os.remove(tmp)))


@router.post("/packages/{package_id}/open")
def open_package_folder(package_id: int, db: Session = Depends(get_db)):
    """Open the folder in Windows Explorer. Desktop app on Windows only: on a
    server the folder is on another computer, so use "Download .zip"."""
    from app import config
    p = _package(db, package_id)
    if not p.folder or not os.path.isdir(p.folder):
        raise HTTPException(status_code=404, detail="The package folder no longer exists.")
    if config.AUTH_ENABLED or not hasattr(os, "startfile"):
        raise HTTPException(status_code=409, detail="The folder is on the server, so it can't be opened here. Use Download .zip instead.")
    os.startfile(p.folder)  # noqa: S606 - local desktop app, path comes from our own DB
    return {"opened": True}
