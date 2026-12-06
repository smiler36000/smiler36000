"""Dropbox public share links.

Dropbox share links open a viewer.  Appending ``dl=1`` is Dropbox's
documented direct-download switch.  The link's ``rlkey``/``st`` query
parameters are preserved because modern shared links need them.  Private
or expired links fail with Dropbox's own response; ClipPilot never logs in.
"""

from __future__ import annotations

from app.services.retrieval.base import Inspection, ProviderInfo, RetrievalError
from app.services.retrieval.providers.common import build_inspection, classify_normalized, host_of
from app.services.sources import url_import as ui

INFO = ProviderInfo(
    id="dropbox",
    name="Dropbox",
    method="public_share_link",
    retrievable=True,
    description=(
        "A public Dropbox file link. ClipPilot uses Dropbox's documented dl=1 direct-download "
        "form. The link must still be active and shared with anyone who has it."
    ),
    examples=("https://www.dropbox.com/scl/fi/<id>/video.mp4?rlkey=…",),
)

_HOSTS = {"dropbox.com", "www.dropbox.com", "dl.dropboxusercontent.com"}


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
        message="Dropbox share link detected. The file itself (not a folder) must still be shared.",
        details={"original_url": (url or "").strip()},
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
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
