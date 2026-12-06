"""Internet Archive item pages.

An ``archive.org/details/<identifier>`` page is an HTML catalogue entry,
not a video.  The Internet Archive publishes an official metadata API for
each item, including the list of files and their formats.  This provider
reads that metadata and chooses a video file from the item; the normal
safe downloader then fetches it.  Internet Archive's terms permit
downloading its public files.

No metadata is invented: if the item has no downloadable video, the user
gets a clear error.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlsplit

from app.config import CONTACT_URL, MAX_VIDEO_SIZE
from app.services.retrieval.base import Inspection, ProviderInfo, RetrievalError
from app.services.retrieval.providers.common import build_inspection, classify_normalized, host_of
from app.services.sources import url_import as ui

logger = logging.getLogger(__name__)

INFO = ProviderInfo(
    id="internet_archive",
    name="Internet Archive",
    method="official_metadata_api",
    retrievable=True,
    description=(
        "An Internet Archive item page. ClipPilot reads the item's official metadata, "
        "selects a real video file and downloads that file. Public Internet Archive "
        "downloads are permitted by the site's terms."
    ),
    examples=("https://archive.org/details/<identifier>",),
)

_HOSTS = {"archive.org", "www.archive.org"}
_IDENTIFIER = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
_VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".ogv")
_UA = (
    f"ClipPilotAI/0.3 ({CONTACT_URL + '; ' if CONTACT_URL else ''}local video importer)"
)
_METADATA_TIMEOUT = 20
_METADATA_MAX = 2 * 1024 * 1024


def identify(url: str) -> bool:
    if host_of(url) not in _HOSTS:
        return False
    path = urlsplit((url or "").strip()).path
    return bool(re.match(r"^/(details|embed)/[^/]+/?$", path, re.I))


def _identifier(url: str) -> str:
    path = urlsplit((url or "").strip()).path
    m = re.match(r"^/(?:details|embed)/([^/]+)/?$", path, re.I)
    identifier = (m.group(1) if m else "").strip()
    if not _IDENTIFIER.match(identifier):
        raise RetrievalError("That Internet Archive link doesn't contain a valid item identifier.")
    return identifier


def _fetch_metadata(identifier: str) -> Dict[str, Any]:
    """Read the official item metadata JSON (fixed host, size-limited)."""
    url = f"https://archive.org/metadata/{quote(identifier)}"
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=_METADATA_TIMEOUT) as response:
            raw = response.read(_METADATA_MAX + 1)
    except (urllib.error.URLError, urllib.error.HTTPError, OSError, TimeoutError) as e:
        raise RetrievalError(f"Couldn't read the Internet Archive item metadata: {e}")
    if len(raw) > _METADATA_MAX:
        raise RetrievalError("The Internet Archive item metadata is unexpectedly large.")
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise RetrievalError("The Internet Archive returned metadata that couldn't be read.")
    if not isinstance(data, dict) or data.get("is_dark"):
        raise RetrievalError("This Internet Archive item isn't available for public download.")
    return data


def _score(file: Dict[str, Any]) -> int:
    name = (file.get("name") or "").lower()
    fmt = (file.get("format") or "").lower()
    if not name.endswith(_VIDEO_EXTS):
        return -1
    if any(word in name for word in ("thumb", "sample", "preview")):
        return -1
    score = 0
    if name.endswith(".mp4"):
        score += 100
    if "h.264" in fmt or "h264" in fmt or "mpeg4" in fmt:
        score += 50
    if "512kb" in fmt or "mpeg4" in fmt:
        score += 10
    if "webm" in fmt or name.endswith(".webm"):
        score += 20
    # Smaller derivatives are kinder to an 8 GB machine, but don't pick a
    # tiny thumbnail-like clip.
    size = _int(file.get("size"))
    if size and size < 5 * 1024 * 1024:
        score -= 5
    return score


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _choose_video(metadata: Dict[str, Any]) -> Dict[str, Any]:
    candidates: List[Dict[str, Any]] = []
    for file in metadata.get("files") or []:
        if not isinstance(file, dict):
            continue
        score = _score(file)
        if score < 0:
            continue
        size = _int(file.get("size"))
        if size is not None and size > MAX_VIDEO_SIZE:
            continue
        candidates.append({**file, "_score": score})
    if not candidates:
        raise RetrievalError(
            "This Internet Archive item has no video file that ClipPilot can download. "
            "Open the item on archive.org and choose a video file instead."
        )
    return max(candidates, key=lambda f: (f["_score"], -( _int(f.get("size")) or 0)))


def resolve_item(url: str) -> str:
    identifier = _identifier(url)
    metadata = _fetch_metadata(identifier)
    file = _choose_video(metadata)
    name = (file.get("name") or "").strip()
    if not name:
        raise RetrievalError("The Internet Archive item metadata has no usable file name.")
    direct = f"https://archive.org/download/{quote(identifier)}/{quote(name, safe='')}"
    logger.info("Internet Archive item %s -> %s", identifier, direct)
    return direct


def inspect(url: str, lookup: bool = True) -> Inspection:
    host = host_of(url)
    try:
        identifier = _identifier(url)
    except RetrievalError as e:
        return build_inspection(
            provider=INFO.id, provider_name=INFO.name, method=INFO.method,
            url=(url or "").strip(), host=host, kind="licensed", site=INFO.name,
            retrievable=False, error=str(e),
        )
    return build_inspection(
        provider=INFO.id,
        provider_name=INFO.name,
        method=INFO.method,
        url=(url or "").strip(),
        host=host,
        kind="licensed",
        site=INFO.name,
        message=(
            "Internet Archive item detected. ClipPilot will read the item's official metadata "
            "and choose a real video file when you press Get clips."
        ),
        details={"archive_identifier": identifier, "needs_resolution": True},
    )


def prepare(url: str, permission_confirmed: bool = False) -> str:
    direct = resolve_item(url)
    ui.classify(direct)  # same safety rules as every other download
    return direct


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
