"""YouTube source API.

GET  /api/sources/providers              YouTube capability (and whether yt-dlp/Deno are installed)
POST /api/sources/url/check              validate a YouTube link and read its public details (no media)
POST /api/sources/youtube/validate       same, in the shape older screens expect
POST /api/sources/url/import             queue retrieval (permission confirmation required)
GET  /api/sources/url/imports            recent imports
GET  /api/sources/url/imports/{id}       one import's progress
POST /api/sources/url/imports/{id}/cancel

Retrieval runs on the separate single import worker; when ``auto_analyze``
is set ("Get Clips") the analysis is queued as soon as the video passes
FFprobe.
"""

import threading
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import UrlImport, get_db
from app.services.retrieval import inspect_source, prepare_import, provider_catalog
from app.services.retrieval.base import ProviderUnavailable, RetrievalError
from app.services.url_policy import UrlImportBlocked, check_url_import, url_import_status
from app.utils.job_manager import import_manager

router = APIRouter(tags=["sources"])
_import_lock = threading.Lock()
ACTIVE = ("pending", "downloading", "checking")


class ValidateRequest(BaseModel):
    url: str
    lookup: bool = True


class UrlRequest(BaseModel):
    url: str
    permission_confirmed: bool = False
    auto_analyze: bool = False
    length_preset: Optional[str] = None
    lookup: bool = True
    retrieval_mode: Optional[str] = None     # auto (default) | full | audio_first


def import_to_dict(i: UrlImport) -> dict:
    return {
        "import_id": i.id, "url": i.url, "host": i.host, "kind": i.kind, "site": i.site,
        "provider": i.provider, "retrieval_method": i.retrieval_method,
        "status": i.status, "progress": i.progress, "bytes_done": i.bytes_done, "bytes_total": i.bytes_total,
        "file_name": i.file_name, "message": i.message, "project_id": i.project_id,
        "auto_analyze": bool(i.auto_analyze), "length_preset": i.length_preset,
        "retrieval_mode": i.retrieval_mode,
        "created_at": i.created_at, "completed_at": i.completed_at,
    }


def _url_import_allowed():
    try:
        check_url_import()
    except UrlImportBlocked as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.get("/providers")
def list_sources():
    return {"providers": provider_catalog(), "url_import": url_import_status()}


@router.post("/url/check", dependencies=[Depends(_url_import_allowed)])
async def check_url(body: UrlRequest):
    """Validate a YouTube link and report whether the video can be retrieved. No download."""
    return await run_in_threadpool(inspect_source, body.url, body.lookup)


@router.post("/youtube/validate", dependencies=[Depends(_url_import_allowed)])
async def validate_youtube(body: ValidateRequest):
    data = await run_in_threadpool(inspect_source, body.url, body.lookup)
    yt = data.get("youtube") or {}
    return {
        "valid": bool(data.get("valid")),
        "error": data.get("error"),
        "video_id": yt.get("video_id"),
        "canonical_url": yt.get("canonical_url"),
        "is_short": bool(yt.get("is_short")),
        "playlist_ignored": bool(yt.get("playlist_ignored")),
        "metadata": data.get("metadata"),
        "video": yt.get("video"),
        "retrievable": bool(data.get("retrievable")),
        "content_retrieved": False,
        "message": data.get("message"),
    }


@router.post("/url/import", dependencies=[Depends(_url_import_allowed)])
def start_url_import(body: UrlRequest, db: Session = Depends(get_db)):
    try:
        info = prepare_import(body.url, permission_confirmed=bool(body.permission_confirmed))
    except (ProviderUnavailable, RetrievalError) as e:
        raise HTTPException(status_code=400, detail=str(e))

    with _import_lock:
        active = db.query(UrlImport).filter(UrlImport.url == info["url"], UrlImport.status.in_(ACTIVE)).first()
        if active:
            raise HTTPException(status_code=409, detail="This video is already being retrieved")
        imp = UrlImport(url=info["url"], host=info["host"], kind=info["kind"], site=info["site"],
                        provider=info["provider"], retrieval_method=info["method"],
                        permission_confirmed=True, status="pending",
                        auto_analyze=bool(body.auto_analyze),
                        length_preset=body.length_preset if body.length_preset in ("short", "medium", "long") else None,
                        retrieval_mode=body.retrieval_mode if body.retrieval_mode in ("full", "audio_first") else "auto",
                        message="Waiting in the import queue")
        db.add(imp)
        db.commit()
        db.refresh(imp)
    import_manager.submit("url_import", imp.id)
    return import_to_dict(imp)


@router.get("/url/imports")
def list_url_imports(db: Session = Depends(get_db)):
    return [import_to_dict(i) for i in db.query(UrlImport).order_by(UrlImport.id.desc()).limit(20)]


@router.get("/url/imports/{import_id}")
def get_url_import(import_id: int, db: Session = Depends(get_db)):
    imp = db.get(UrlImport, import_id)
    if imp is None:
        raise HTTPException(status_code=404, detail="Import not found")
    return import_to_dict(imp)


@router.post("/url/imports/{import_id}/cancel")
def cancel_url_import(import_id: int, db: Session = Depends(get_db)):
    imp = db.get(UrlImport, import_id)
    if imp is None:
        raise HTTPException(status_code=404, detail="Import not found")
    if imp.status not in ACTIVE:
        return import_to_dict(imp)
    import_manager.cancel("url_import", imp.id)
    if imp.status == "pending":
        imp.status, imp.message = "cancelled", "Cancelled by user"
        db.commit()
    return import_to_dict(imp)
