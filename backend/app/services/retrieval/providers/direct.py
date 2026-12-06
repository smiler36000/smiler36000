"""Direct file links and known free-licence hosts.

This is the fallback provider.  It accepts a direct ``https://`` URL to a
video file (``.mp4``/``.mov``/``.mkv``/``.webm`` content) and marks known
free-licence collections as licensed.  Everything else needs the user to
confirm they own the video or have permission to download it.
"""

from __future__ import annotations

from app.services.retrieval.base import Inspection, ProviderInfo
from app.services.retrieval.providers.common import build_inspection, host_of
from app.services.sources import url_import as ui

INFO = ProviderInfo(
    id="direct",
    name="Direct video link",
    method="https_direct",
    retrievable=True,
    description=(
        "A direct HTTPS link to an MP4, MOV, MKV or WebM file. Known free-licence "
        "collections are marked licensed; other links need your permission confirmation."
    ),
    examples=("https://example.com/video.mp4", "https://archive.org/download/<item>/video.mp4"),
)


def identify(url: str) -> bool:
    return True


def inspect(url: str, lookup: bool = True) -> Inspection:
    host = host_of(url)
    try:
        info = ui.classify(url)
    except ui.UrlImportError as e:
        text = str(e)
        platform = "blocked"
        for key, label in (
            ("YouTube", "youtube"), ("TikTok", "tiktok"), ("Instagram", "instagram"),
            ("Facebook", "facebook"), ("X (Twitter)", "x"), ("Twitch", "twitch"),
            ("Vimeo", "vimeo"), ("Dailymotion", "dailymotion"),
        ):
            if key in text:
                platform = label
                break
        return build_inspection(
            provider=INFO.id if platform == "blocked" else platform,
            provider_name="Unsupported platform" if platform != "blocked" else INFO.name,
            method="not_supported" if platform != "blocked" else INFO.method,
            url=(url or "").strip(), host=host, kind="own", site=None,
            retrievable=False, error=text, needs_permission=False,
        )
    return build_inspection(
        provider=INFO.id,
        provider_name=INFO.name,
        method=INFO.method,
        url=info["url"],
        host=info["host"],
        kind=info["kind"],
        site=info.get("site"),
        message=(
            f"{info['site']}: downloads are allowed by the site's terms. Check the "
            "individual video's licence before publishing."
            if info.get("site")
            else "Direct video link. Confirm that you own it or have permission to download it."
        ),
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
    return ui.classify(url)["url"]


def catalog() -> dict:
    return {
        "id": INFO.id,
        "name": INFO.name,
        "method": INFO.method,
        "retrievable": INFO.retrievable,
        "description": INFO.description,
        "examples": list(INFO.examples),
        "requires_permission": True,
        "licensed_sites": sorted(set(ui.LICENSED_SITES.values())),
    }
