"""YouTube: the only supported source.  Metadata and owner routes only.

СlipPilot does not retrieve video/audio from YouTube.  The authorised
methods that exist are:

* **public metadata** through YouTube's official oEmbed endpoint (title,
  channel, thumbnail URL) — this returns no media;
* **owner download** through YouTube Studio or Google Takeout — the owner
  obtains the file with YouTube's own tools and then chooses it locally.

There is no official API that returns the media stream for an arbitrary
public YouTube URL, so automatic retrieval is reported as unavailable
instead of being faked with metadata or a thumbnail.
"""

from __future__ import annotations

from app.services.retrieval.base import Inspection, ProviderInfo, ProviderUnavailable, RetrievalError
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
    method="official_metadata_and_owner_file",
    retrievable=False,
    description=(
        "Validates a YouTube video and reads its public title/channel with YouTube's "
        "official oEmbed endpoint. YouTube's official APIs never provide the video file: "
        "owners download their own upload in YouTube Studio or Google Takeout and choose "
        "that local file. ClipPilot does not bypass YouTube's restrictions."
    ),
    examples=(
        "https://www.youtube.com/watch?v=…",
        "https://youtu.be/…",
        "https://www.youtube.com/shorts/…",
        "https://www.youtube.com/embed/…",
    ),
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
    "YouTube does not provide the video file to third-party apps: its official APIs return "
    "metadata, never media, and ClipPilot will not bypass that restriction. "
    "Automatic retrieval is therefore unavailable. If you own this video, download it with "
    "YouTube Studio (Options → Download) or Google Takeout, then choose that file here. "
    "For someone else's video, ask the creator for the original file with permission."
)

AUTHORIZED_METHODS = (
    {
        "id": "official_metadata",
        "name": "Official metadata lookup (oEmbed)",
        "available": True,
        "returns_media": False,
        "requires_owner_action": False,
        "description": "Public title, channel and thumbnail URL only. No video or audio.",
    },
    {
        "id": "owner_studio_download",
        "name": "YouTube Studio download (owner)",
        "available": True,
        "returns_media": True,
        "requires_owner_action": True,
        "description": "The channel owner downloads their own upload in YouTube Studio, then chooses the file locally.",
    },
    {
        "id": "owner_google_takeout",
        "name": "Google Takeout (owner)",
        "available": True,
        "returns_media": True,
        "requires_owner_action": True,
        "description": "The owner exports their own uploads through Google Takeout, then chooses the file locally.",
    },
)


def identify(url: str) -> bool:
    host = host_of(url)
    return host_is(host, *_HOSTS) or host_under(host, *_EMBED_HOSTS)


def _owner_details(video_id: str | None, parsed: dict | None, metadata: dict | None) -> dict:
    return {
        "video_id": video_id,
        "canonical_url": parsed["canonical_url"] if parsed else None,
        "is_short": bool(parsed and parsed["is_short"]),
        "playlist_ignored": bool(parsed and parsed["playlist_ignored"]),
        "metadata": metadata,
        "metadata_status": (metadata or {}).get("status", "not_requested"),
        "metadata_retrieved": (metadata or {}).get("status") == "ok",
        "content_retrieved": False,
        "content_status": "unavailable_by_platform_policy",
        "automatic_retrieval": False,
        "owner_file_required": True,
        "authorized_methods": [dict(m) for m in AUTHORIZED_METHODS],
        "official_links": official_download_links(video_id) if video_id else {},
    }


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
            details={"youtube": {
                "metadata_status": "invalid_link",
                "metadata_retrieved": False,
                "content_retrieved": False,
                "content_status": "not_attempted",
                "automatic_retrieval": False,
                "owner_file_required": True,
                "authorized_methods": [dict(m) for m in AUTHORIZED_METHODS],
            }},
        )

    metadata = fetch_oembed(parsed["video_id"]) if lookup else None
    metadata_ok = (metadata or {}).get("status") == "ok"
    title = (metadata or {}).get("title")
    message = (
        f"YouTube link validated. Public metadata found for “{title}”."
        if metadata_ok and title
        else "YouTube link validated."
    )
    message += " The video file itself is available only to its owner through YouTube Studio or Google Takeout."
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
        details={"youtube": _owner_details(parsed["video_id"], parsed, metadata)},
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
    """Always refuse: no authorised method returns an arbitrary YouTube file.

    The owner path (Studio/Takeout file) goes through the normal upload API,
    where the user chooses a local file and the YouTube link is a reference.
    """
    try:
        parsed = parse_youtube_url(url)
    except YouTubeLinkError as e:
        raise RetrievalError(str(e))
    raise ProviderUnavailable(
        EXPLANATION,
        provider=INFO.id,
        details={
            "video_id": parsed["video_id"],
            "canonical_url": parsed["canonical_url"],
            "content_retrieved": False,
            "automatic_retrieval": False,
            "owner_file_required": True,
            "official_links": official_download_links(parsed["video_id"]),
        },
    )


def catalog() -> dict:
    return {
        "id": INFO.id,
        "name": INFO.name,
        "method": INFO.method,
        "retrievable": INFO.retrievable,
        "metadata_only": True,
        "owner_file_required": True,
        "description": INFO.description,
        "examples": list(INFO.examples),
        "requires_permission": False,
        "authorized_methods": [dict(m) for m in AUTHORIZED_METHODS],
    }
