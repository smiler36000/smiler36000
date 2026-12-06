"""YouTube source API.

GET  /api/sources/providers          YouTube capability catalogue
POST /api/sources/url/check          validate a YouTube link; downloads nothing
POST /api/sources/youtube/validate   YouTube link + public metadata (no media)
POST /api/sources/url/import         refused: automatic YouTube retrieval is unavailable

ClipPilot is YouTube-only.  ``/url/check`` reports ``retrievable: false`` for
a valid YouTube link because no authorised YouTube API returns the media
file.  The only content path is the owner's own Studio/Takeout download,
which is uploaded locally through ``/api/upload`` with the validated
YouTube link attached as a reference.
"""

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services.retrieval import inspect_source, prepare_import, provider_catalog
from app.services.retrieval.base import ProviderUnavailable, RetrievalError

router = APIRouter(tags=["sources"])


class ValidateRequest(BaseModel):
    url: str
    lookup: bool = True


class UrlRequest(BaseModel):
    url: str
    permission_confirmed: bool = False
    # Kept for compatibility with older clients; they are not used.
    auto_analyze: bool = False
    length_preset: Optional[str] = None
    lookup: bool = True


@router.get("/providers")
def list_sources():
    """Supported source(s) and whether they return an actual video."""
    return {"providers": provider_catalog()}


@router.post("/url/check")
def check_url(body: UrlRequest):
    """Validate a link and report whether an actual video can be retrieved.

    This makes no video download.  A valid YouTube link returns its public
    metadata with ``retrievable: false`` because no authorised YouTube API
    returns the file.  Non-YouTube links are rejected with a clear message.
    """
    return inspect_source(body.url, lookup=body.lookup)


@router.post("/youtube/validate")
async def validate_youtube(body: ValidateRequest):
    """Validate a YouTube link and look up public metadata only.

    Returns the parsed video id, canonical URL, oEmbed metadata and the
    official owner-download links.  Never downloads media.
    """
    data = await run_in_threadpool(inspect_source, body.url, body.lookup)
    yt = data.get("youtube") or {}
    valid = bool(data.get("valid"))
    return {
        "valid": valid,
        "error": None if valid else data.get("error"),
        "video_id": yt.get("video_id"),
        "canonical_url": yt.get("canonical_url"),
        "is_short": bool(yt.get("is_short")),
        "playlist_ignored": bool(yt.get("playlist_ignored")),
        "metadata": yt.get("metadata"),
        "links": yt.get("official_links") or {},
        "retrievable": False,
        "automatic_retrieval": False,
        "content_retrieved": False,
        "owner_file_required": True,
        "authorized_methods": yt.get("authorized_methods") or [],
        "message": data.get("message"),
    }


@router.post("/url/import")
def start_url_import(body: UrlRequest):
    """Refuse automatic retrieval with an explanation.

    YouTube's official APIs do not expose media streams.  Use YouTube
    Studio / Google Takeout to download your own video, then upload that
    file through ``POST /api/upload`` with ``source_url`` set to the link.
    """
    try:
        prepare_import(body.url, permission_confirmed=bool(body.permission_confirmed))
    except ProviderUnavailable as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RetrievalError as e:
        raise HTTPException(status_code=400, detail=str(e))
    raise HTTPException(
        status_code=400,
        detail="Automatic retrieval is unavailable. Download your own video in YouTube "
               "Studio or Google Takeout, then choose that file here.",
    )
