"""YouTube: the only supported source.

ClipPilot validates a single YouTube video, reads its public details with
yt-dlp (no media), and - after the user confirms they own the video, have
the creator's permission, or that it carries a reuse licence - retrieves the
actual video file with yt-dlp.  Public access only: no cookies, sign-in,
DRM circumvention, geo-bypass or bot-check bypass.  Metadata or a thumbnail
is never treated as the video.
"""

from __future__ import annotations

from app.services.retrieval.base import Inspection, ProviderInfo, RetrievalError
from app.services.retrieval.providers.common import build_inspection, host_is, host_of, host_under
from app.services.sources import youtube_download as yd
from app.services.sources.youtube import YouTubeLinkError, parse_youtube_url

INFO = ProviderInfo(
    id="youtube",
    name="YouTube",
    method="yt_dlp_public",
    retrievable=True,
    description=(
        "Retrieves public or unlisted YouTube videos you own, have permission to use, or that "
        "carry a reuse licence, using yt-dlp (max 720p, stored on D:). No sign-in, cookies, "
        "DRM circumvention or restriction bypass: private, members-only, age-restricted, live "
        "and DRM-protected videos are refused."
    ),
    examples=(
        "https://www.youtube.com/watch?v=…",
        "https://youtu.be/…",
        "https://www.youtube.com/shorts/…",
        "https://www.youtube.com/embed/…",
    ),
)

_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}
_EMBED_HOSTS = {"youtube-nocookie.com", "www.youtube-nocookie.com"}

PERMISSION_TEXT = ("I own this video, have the creator's permission, or it has a reuse licence "
                   "(Creative Commons Attribution).")


def identify(url: str) -> bool:
    host = host_of(url)
    return host_is(host, *_HOSTS) or host_under(host, *_EMBED_HOSTS)


def inspect(url: str, lookup: bool = True) -> Inspection:
    host = host_of(url)
    try:
        parsed = parse_youtube_url(url)
    except YouTubeLinkError as e:
        return build_inspection(provider=INFO.id, provider_name=INFO.name, method=INFO.method,
                                url=(url or "").strip(), host=host, kind="own", site=None,
                                retrievable=False, error=str(e), needs_permission=False,
                                details={"youtube": {"valid": False}})

    yt = {
        "valid": True,
        "video_id": parsed["video_id"],
        "canonical_url": parsed["canonical_url"],
        "is_short": parsed["is_short"],
        "playlist_ignored": parsed["playlist_ignored"],
        "permission_text": PERMISSION_TEXT,
        "content_retrieved": False,       # only true once a file exists and passed FFprobe
    }
    tool = yd.retrieval_status()
    yt["tool"] = tool
    if not tool["available"]:
        return build_inspection(provider=INFO.id, provider_name=INFO.name, method=INFO.method,
                                url=parsed["canonical_url"], host=host, kind="own", site=None,
                                retrievable=False, error=f"YouTube retrieval isn't set up: {tool['reason']}",
                                details={"youtube": yt})
    if not lookup:
        return build_inspection(provider=INFO.id, provider_name=INFO.name, method=INFO.method,
                                url=parsed["canonical_url"], host=host, kind="own", site=None,
                                retrievable=True, message="YouTube link is valid.", details={"youtube": yt})
    try:
        summary = yd.inspect(parsed["canonical_url"])
    except yd.YouTubeRetrievalError as e:
        return build_inspection(provider=INFO.id, provider_name=INFO.name, method=INFO.method,
                                url=parsed["canonical_url"], host=host, kind="own", site=None,
                                retrievable=False, error=str(e), details={"youtube": yt})
    yt["video"] = summary
    error = " ".join(summary["blockers"]) or None
    message = None if error else (
        f"Ready to retrieve “{summary.get('title')}”"
        + (" (Creative Commons Attribution licence)." if summary.get("reuse_licence") else ".")
    )
    return build_inspection(provider=INFO.id, provider_name=INFO.name, method=INFO.method,
                            url=parsed["canonical_url"], host=host,
                            kind="licensed" if summary.get("reuse_licence") else "own",
                            site="YouTube", retrievable=summary["retrievable"], error=error,
                            message=message, needs_permission=True,
                            metadata={"title": summary.get("title"), "author_name": summary.get("channel"),
                                      "thumbnail_url": summary.get("thumbnail"),
                                      "duration": summary.get("duration"), "licence": summary.get("licence")},
                            details={"youtube": yt})


def prepare(url: str, permission_confirmed: bool = False) -> str:
    """Validated canonical URL for the download job.  Permission is required."""
    try:
        parsed = parse_youtube_url(url)
    except YouTubeLinkError as e:
        raise RetrievalError(str(e))
    tool = yd.retrieval_status()
    if not tool["available"]:
        raise RetrievalError(f"YouTube retrieval isn't set up: {tool['reason']}")
    if not permission_confirmed:
        raise RetrievalError("Confirm that you own this video, have the creator's permission, "
                             "or that it has a reuse licence.")
    return parsed["canonical_url"]


def catalog() -> dict:
    return {
        "id": INFO.id,
        "name": INFO.name,
        "method": INFO.method,
        "retrievable": yd.retrieval_status()["available"],
        "metadata_only": False,
        "description": INFO.description,
        "examples": list(INFO.examples),
        "requires_permission": True,
        "permission_text": PERMISSION_TEXT,
        "max_height": yd.YOUTUBE_MAX_HEIGHT,
        "tool": yd.retrieval_status(),
    }
