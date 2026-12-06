"""Ordered provider registry.

Order matters: YouTube and page-style providers are checked before the
generic direct-file provider.  The generic provider is the fallback and
must stay last.
"""

from app.services.retrieval.providers import (
    archive_org,
    direct,
    dropbox,
    google_drive,
    wikimedia,
    youtube,
)

REGISTRY = (
    youtube,
    google_drive,
    dropbox,
    archive_org,
    wikimedia,
    direct,
)

__all__ = ["REGISTRY"]
