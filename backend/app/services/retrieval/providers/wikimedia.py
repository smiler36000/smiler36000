"""Wikimedia Commons file pages.

The page ``https://commons.wikimedia.org/wiki/File:<name>`` is HTML.  The
official ``Special:Redirect/file`` endpoint redirects to the actual media
file on ``upload.wikimedia.org``.  Wikimedia Commons only accepts freely
licensed or public-domain media, and this redirect is the documented way
for tools to resolve a file page.
"""

from __future__ import annotations

from urllib.parse import quote, unquote, urlsplit

from app.services.retrieval.base import Inspection, ProviderInfo, RetrievalError
from app.services.retrieval.providers.common import build_inspection, classify_normalized, host_of
from app.services.sources import url_import as ui

INFO = ProviderInfo(
    id="wikimedia_commons",
    name="Wikimedia Commons",
    method="official_redirect",
    retrievable=True,
    description=(
        "A Wikimedia Commons file page. ClipPilot uses Commons' official file redirect "
        "to reach the real media file. Commons hosts freely licensed/public-domain media."
    ),
    examples=("https://commons.wikimedia.org/wiki/File:Example.webm",),
)


def identify(url: str) -> bool:
    parts = urlsplit((url or "").strip())
    if (parts.hostname or "").lower().rstrip(".") != "commons.wikimedia.org":
        return False
    return parts.path.startswith("/wiki/File:") or parts.path.startswith("/wiki/Special:Redirect/file/")


def _filename(url: str) -> str:
    path = urlsplit((url or "").strip()).path
    if path.startswith("/wiki/Special:Redirect/file/"):
        name = path[len("/wiki/Special:Redirect/file/"):]
    elif path.startswith("/wiki/File:"):
        name = path[len("/wiki/File:"):]
    else:
        name = ""
    name = unquote(name).replace("_", " ").strip()
    if not name or "/" in name or "\\" in name or len(name) > 240:
        raise RetrievalError("That Wikimedia Commons link doesn't contain a valid file name.")
    return name


def _redirect(url: str) -> str:
    name = _filename(url)
    return f"https://commons.wikimedia.org/wiki/Special:Redirect/file/{quote(name, safe='')}"


def inspect(url: str, lookup: bool = True) -> Inspection:
    host = host_of(url)
    try:
        normalised = _redirect(url)
        info = ui.classify(normalised)
    except (RetrievalError, ui.UrlImportError) as e:
        return build_inspection(
            provider=INFO.id, provider_name=INFO.name, method=INFO.method,
            url=(url or "").strip(), host=host, kind="licensed", site=INFO.name,
            retrievable=False, error=str(e),
        )
    return build_inspection(
        provider=INFO.id,
        provider_name=INFO.name,
        method=INFO.method,
        url=normalised,
        host=host,
        kind=info["kind"],
        site=info.get("site") or INFO.name,
        message="Wikimedia Commons file detected. The official redirect will resolve to the media file.",
        details={"original_url": (url or "").strip(), "needs_resolution": True},
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
    return _redirect(url)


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
