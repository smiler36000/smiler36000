"""Video source API: provider discovery and URL import.

GET  /api/sources/providers            supported providers + capabilities
POST /api/sources/url/check            identify a link; downloads nothing
POST /api/sources/url/import           queue an actual retrieval
GET  /api/sources/url/imports          recent imports
GET  /api/sources/url/imports/{id}     import status
POST /api/sources/url/imports/{id}/cancel
POST /api/sources/youtube/validate     YouTube link + public metadata only

``/url/check`` returns ``retrievable: false`` for YouTube (with public
metadata) because no authorised YouTube API returns the media file.  The
other providers return a real video through the shared safe downloader.
"""

import threading
from typing import Optional

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services.sources.youtube import (
    YouTubeLinkError,
    fetch_oembed,
    official_download_links,
    parse_youtube_url,
)

router = APIRouter(tags=["sources"])


class ValidateRequest(BaseModel):
    url: str
    lookup: bool = True


@router.post("/youtube/validate")
async def validate_youtube(body: ValidateRequest):
    try:
        info = parse_youtube_url(body.url)
    except YouTubeLinkError as e:
        return {"valid": False, "error": str(e)}

    metadata = await run_in_threadpool(fetch_oembed, info["video_id"]) if body.lookup else None
    return {
        "valid": True,
        **info,
        "metadata": metadata,
        "links": official_download_links(info["video_id"]),
        "downloads_video": False,  # explicit: ClipPilot never downloads from YouTube
    }


# ------------------------------------------------------------------ direct URL import (Phase 8)
# POST /api/sources/url/check              {"url"}  -> is the link allowed? (no download)
# POST /api/sources/url/import             {"url", "permission_confirmed"}  -> queue a download
# GET  /api/sources/url/imports            recent imports
# GET  /api/sources/url/imports/{id}       status
# POST /api/sources/url/imports/{id}/cancel

from fastapi import Depends, HTTPException  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import UrlImport, get_db  # noqa: E402
from app.services.retrieval import inspect_source, prepare_import, provider_catalog  # noqa: E402
from app.services.retrieval.base import ProviderUnavailable, RetrievalError  # noqa: E402
from app.utils.job_manager import import_manager  # noqa: E402

# Two simultaneous "Get clips" requests must not create duplicate downloads.
_import_lock = threading.Lock()


class UrlRequest(BaseModel):
    url: str
    permission_confirmed: bool = False
    # "Get Clips": analyse automatically once the video is in
    auto_analyze: bool = False
    length_preset: Optional[str] = None
    # YouTube public metadata lookup (never fetches the video)
    lookup: bool = True


def import_to_dict(i: UrlImport) -> dict:
    return {
        "import_id": i.id, "url": i.url, "host": i.host, "kind": i.kind, "site": i.site,
        "provider": i.provider, "retrieval_method": i.retrieval_method,
        "status": i.status, "progress": i.progress, "bytes_done": i.bytes_done, "bytes_total": i.bytes_total,
        "file_name": i.file_name, "message": i.message, "project_id": i.project_id, "auto_analyze": bool(i.auto_analyze),
        "created_at": i.created_at, "completed_at": i.completed_at,
    }


@router.get("/providers")
def list_sources():
    """Supported retrieval providers and whether they return an actual video."""
    return {"providers": provider_catalog()}


@router.post("/url/check")
def check_url(body: UrlRequest):
    """Identify the link and report whether a real video can be retrieved.

    This makes no video download.  YouTube returns its public metadata with
    ``retrievable: false`` because no authorised YouTube API returns the file.
    """
    return inspect_source(body.url, lookup=body.lookup)


@router.post("/url/import")
def start_url_import(body: UrlRequest, db: Session = Depends(get_db)):
    try:
        info = prepare_import(body.url, permission_confirmed=bool(body.permission_confirmed))
    except ProviderUnavailable as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RetrievalError as e:
        raise HTTPException(status_code=400, detail=str(e))

    with _import_lock:
        active = db.query(UrlImport).filter(UrlImport.url == info["url"],
                                            UrlImport.status.in_(["pending", "downloading", "checking"])).first()
        if active:
            raise HTTPException(status_code=409, detail="This link is already being imported")
        imp = UrlImport(url=info["url"], host=info["host"], kind=info["kind"], site=info["site"] or None,
                        provider=info["provider"], retrieval_method=info["method"],
                        permission_confirmed=bool(body.permission_confirmed), status="pending",
                        auto_analyze=bool(body.auto_analyze),
                        length_preset=body.length_preset if body.length_preset in ("short", "medium", "long") else None,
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
    if imp.status not in ("pending", "downloading", "checking"):
        return import_to_dict(imp)
    import_manager.cancel("url_import", imp.id)
    if imp.status == "pending":
        imp.status, imp.message = "cancelled", "Cancelled by user"
        db.commit()
    return import_to_dict(imp)
