"""YouTube: official metadata only.  ClipPilot does not retrieve video files.

YouTube's official APIs (Data API v3, oEmbed) expose titles, channels,
thumbnails and embed information.  They do not expose the video/audio
streams.  YouTube's terms also prohibit third-party downloading except
through YouTube's own features (for example an owner downloading their
upload in YouTube Studio).  There is therefore no authorised retrieval
path for an arbitrary public YouTube URL.

This provider keeps the link useful: it validates it, fetches public
metadata with the official oEmbed endpoint when available, and points the
owner at YouTube's permitted download routes.  It never returns a video
file and never pretends that metadata is content.
"""

from __future__ import annotations

from app.services.retrieval.base import Inspection, ProviderInfo, ProviderUnavailable
from app.services.retrieval.providers.common import build_inspection, host_is, host_of, host_under
from app.services.sources.youtube import (
    YouTubeLinkError,
    fetch_oembed,
    official_download_links,
    parse_youtube_url,
)

INFO = ProviderInfo(
    id="youtube",
    name="YouTube",
    method="official_metadata_only",
    retrievable=False,
    description=(
        "Validates a YouTube video and looks up its public title/channel with YouTube's "
        "official oEmbed endpoint. YouTube's official APIs do not provide the video file, "
        "so ClipPilot never downloads from YouTube."
    ),
    examples=("https://www.youtube.com/watch?v=…", "https://youtu.be/…"),
)

_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}
_EMBED_HOSTS = {"youtube-nocookie.com", "www.youtube-nocookie.com"}

EXPLANATION = (
    "YouTube's official APIs provide metadata only, not video files. ClipPilot did not "
    "retrieve this video. If you own it, download it through YouTube Studio (Options → "
    "Download) or Google Takeout, then paste a Google Drive/Dropbox link. For someone "
    "else's video, ask the creator for the original file with permission."
)


def identify(url: str) -> bool:
    host = host_of(url)
    return host_is(host, *_HOSTS) or host_is(host, *_EMBED_HOSTS)


def inspect(url: str, lookup: bool = True) -> Inspection:
    host = host_of(url)
    try:
        parsed = parse_youtube_url(url)
    except YouTubeLinkError as e:
        return build_inspection(
            provider=INFO.id,
            provider_name=INFO.name,
            method=INFO.method,
            url=(url or "").strip(),
            host=host,
            kind="own",
            site=None,
            retrievable=False,
            error=str(e),
            needs_permission=False,
            details={
                "youtube": {
                    "metadata_status": "invalid_link",
                    "metadata_retrieved": False,
                    "content_retrieved": False,
                    "content_status": "not_attempted",
                }
            },
        )

    metadata = fetch_oembed(parsed["video_id"]) if lookup else None
    metadata_status = (metadata or {}).get("status", "not_requested")
    metadata_ok = metadata_status == "ok"
    message = (
        f"Metadata found for “{metadata.get('title')}”"
        if metadata_ok and metadata and metadata.get("title")
        else "YouTube video link validated"
    )
    message += ". Video content is not available through an authorised API."
    return build_inspection(
        provider=INFO.id,
        provider_name=INFO.name,
        method=INFO.method,
        url=parsed["canonical_url"],
        host=host,
        kind="own",
        site=None,
        retrievable=False,
        error=EXPLANATION,
        needs_permission=False,
        message=message,
        metadata=metadata or {},
        details={
            "youtube": {
                "video_id": parsed["video_id"],
                "canonical_url": parsed["canonical_url"],
                "is_short": parsed["is_short"],
                "playlist_ignored": parsed["playlist_ignored"],
                "metadata": metadata,
                "metadata_status": metadata_status,
                "metadata_retrieved": metadata_ok,
                "content_retrieved": False,
                "content_status": "unavailable_by_policy",
                "official_links": official_download_links(parsed["video_id"]),
            }
        },
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
    # Always refuse, even if someone posts directly to the import endpoint.
    raise ProviderUnavailable(EXPLANATION, provider=INFO.id)


def catalog() -> dict:
    return {
        "id": INFO.id,
        "name": INFO.name,
        "method": INFO.method,
        "retrievable": INFO.retrievable,
        "description": INFO.description,
        "examples": list(INFO.examples),
        "requires_permission": False,
    }
