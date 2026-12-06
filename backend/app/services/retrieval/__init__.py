"""YouTube-only retrieval layer for ClipPilot AI.

ClipPilot validates a single YouTube video and reports its public metadata.
It deliberately does not retrieve media: YouTube's official APIs expose
titles, channels and thumbnails, never the video/audio stream.  The only
authorised content path is the owner downloading their own upload through
YouTube Studio or Google Takeout and choosing that local file.
"""

from app.services.retrieval.service import (
    inspect_source,
    prepare_import,
    provider_catalog,
)

__all__ = ["inspect_source", "prepare_import", "provider_catalog"]
