"""Provider interface and shared helpers (YouTube only).

The provider answers three questions:

* does this link belong to me? (``identify``)
* what is it, and may ClipPilot fetch it? (``inspect``)
* what URL should the downloader retrieve? (``prepare``)

For YouTube, ``inspect`` validates the link and reads public metadata;
``prepare`` always refuses because no authorised API returns the media
file.  Local owner files are handled by the normal upload API.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit

from app.services.retrieval.base import Inspection, RetrievalError  # noqa: F401


def host_of(url: str) -> str:
    raw = (url or "").strip()
    if raw and "://" not in raw:
        raw = "https://" + raw          # "youtube.com/watch?v=..." pasted without a scheme
    try:
        return (urlsplit(raw).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def host_is(host: str, *names: str) -> bool:
    return host in names


def host_under(host: str, *suffixes: str) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def permission_needed(kind: str) -> bool:
    return kind == "own"


def build_inspection(
    *,
    provider: str,
    provider_name: str,
    method: str,
    url: str,
    host: str,
    kind: str,
    site: Optional[str],
    retrievable: bool = True,
    message: Optional[str] = None,
    error: Optional[str] = None,
    details: Optional[dict] = None,
    metadata: Optional[dict] = None,
    needs_permission: Optional[bool] = None,
) -> Inspection:
    return Inspection(
        provider=provider,
        provider_name=provider_name,
        method=method,
        retrievable=retrievable,
        url=url,
        host=host,
        kind=kind,
        site=site,
        needs_permission=permission_needed(kind) if needs_permission is None else needs_permission,
        message=message,
        error=error,
        metadata=metadata or {},
        details=details or {},
    )
