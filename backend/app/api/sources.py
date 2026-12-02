"""Video source API: YouTube link validation and public metadata.

POST /api/sources/youtube/validate  {"url": "...", "lookup": true}

Nothing is downloaded. The response tells the UI whether the link is a
single YouTube video, its public title (via oEmbed, if available), and the
official places where the owner can download it.
"""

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
