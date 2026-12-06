"""Google Drive public share links.

A Drive share link is not a video URL: it opens Drive's viewer.  The
provider converts the documented share-link forms to Drive's direct
``drive.usercontent.google.com/download`` endpoint.  The shared file must
be visible to "Anyone with the link"; ClipPilot never signs in and never
uses a Google account or OAuth token.
"""

from __future__ import annotations

from app.services.retrieval.base import Inspection, ProviderInfo, RetrievalError
from app.services.retrieval.providers.common import build_inspection, classify_normalized, host_of
from app.services.sources import url_import as ui

INFO = ProviderInfo(
    id="google_drive",
    name="Google Drive",
    method="public_share_link",
    retrievable=True,
    description=(
        "A public Google Drive file link. ClipPilot converts it to Drive's official "
        "direct-download endpoint. The file must be shared with “Anyone with the link”."
    ),
    examples=("https://drive.google.com/file/d/<id>/view",),
)

_HOSTS = {"drive.google.com", "drive.usercontent.google.com", "docs.google.com"}


def identify(url: str) -> bool:
    return host_of(url) in _HOSTS


def _normalise(url: str) -> str:
    try:
        return ui.share_link_to_direct(url)
    except ui.UrlImportError as e:
        raise RetrievalError(str(e))


def inspect(url: str, lookup: bool = True) -> Inspection:
    host = host_of(url)
    try:
        normalised = _normalise(url)
    except RetrievalError as e:
        return build_inspection(
            provider=INFO.id, provider_name=INFO.name, method=INFO.method,
            url=(url or "").strip(), host=host, kind="own", site=None,
            retrievable=False, error=str(e),
        )
    info, error = classify_normalized(normalised)
    if error:
        return build_inspection(
            provider=INFO.id, provider_name=INFO.name, method=INFO.method,
            url=normalised, host=host, kind="own", site=None,
            retrievable=False, error=error,
        )
    return build_inspection(
        provider=INFO.id,
        provider_name=INFO.name,
        method=INFO.method,
        url=normalised,
        host=host,
        kind=info["kind"],
        site=info.get("site"),
        message=(
            "Google Drive share link detected. The file must be shared with “Anyone with the link”."
        ),
        details={"original_url": (url or "").strip()},
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
    # Maybe resolve without a network call; access is tested by the downloader.
    return _normalise(url)


def catalog() -> dict:
    return {
        "id": INFO.id,
        "name": INFO.name,
        "method": INFO.method,
        "retrievable": INFO.retrievable,
        "description": INFO.description,
        "examples": list(INFO.examples),
        "requires_permission": True,
    }
