"""Modular, authorised video retrieval for ClipPilot AI.

The retrieval layer decides *what* a link is and whether ClipPilot is
allowed to fetch the actual video file.  It deliberately keeps the
network-safety code in :mod:`app.services.sources.url_import`: providers
only identify/normalise links, while every byte still goes through the
SSRF-safe, size-limited downloader.

Provider modules live in ``retrieval.providers``.  Adding a new provider
means adding one module and registering it in ``providers.REGISTRY``; the
API, job queue and UI need no changes.
"""

from app.services.retrieval.service import (
    inspect_source,
    prepare_import,
    provider_catalog,
)

__all__ = ["inspect_source", "prepare_import", "provider_catalog"]
