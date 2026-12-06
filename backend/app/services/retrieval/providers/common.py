"""Provider interface and shared helpers.

A provider only has to answer three questions:

* does this link belong to me? (``identify``)
* what is it, and may ClipPilot fetch it? (``inspect``)
* what URL should the safe downloader retrieve? (``prepare``)

The actual download, redirect checks, size limits and FFprobe validation
are shared in :mod:`app.services.sources.url_import`, so every provider
gets the same protections.
"""

from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit

from app.services.retrieval.base import Inspection, RetrievalError  # noqa: F401
from app.services.sources import url_import as ui


def host_of(url: str) -> str:
    try:
        return (urlsplit((url or "").strip()).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def host_is(host: str, *names: str) -> bool:
    return host in names


def host_under(host: str, *suffixes: str) -> bool:
    return any(host == s or host.endswith("." + s) for s in suffixes)


def classify_normalized(url: str) -> tuple[dict, str]:
    """Run the shared safety/format rules and return (classify, message)."""
    try:
        return ui.classify(url), ""
    except ui.UrlImportError as e:
        return {}, str(e)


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
