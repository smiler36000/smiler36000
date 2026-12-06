"""Public entry points for YouTube link inspection and import preparation.

ClipPilot is YouTube-only.  ``inspect_source`` validates a single YouTube
video and reports public metadata plus the honest retrieval status.  It never
downloads media.  ``prepare_import`` always refuses automatic retrieval,
because no official YouTube API returns the video file; the owner path is a
locally downloaded file uploaded through ``/api/upload``.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from app.services.retrieval.base import Inspection, ProviderUnavailable, RetrievalError
from app.services.retrieval.providers import REGISTRY

logger = logging.getLogger(__name__)

UNSUPPORTED_MESSAGE = (
    "Only YouTube links are supported. Paste a single video link from "
    "youtube.com/watch?v=, youtu.be/, youtube.com/shorts/ or youtube.com/embed/."
)


def _provider_for(url: str):
    """Return the YouTube provider, or None for every other link."""
    for provider in REGISTRY:
        try:
            if provider.identify(url):
                return provider
        except Exception:  # a provider must never break link checking
            logger.debug("Provider identify failed", exc_info=True)
    return None


def _unsupported(url: str, error: str = UNSUPPORTED_MESSAGE) -> dict:
    return {
        "ok": False,
        "valid": False,
        "error": error,
        "provider": "unsupported",
        "provider_name": "Only YouTube is supported",
        "method": "none",
        "retrievable": False,
        "url": (url or "").strip(),
        "host": "",
        "kind": "own",
        "site": None,
        "needs_permission": False,
        "message": None,
    }


def inspect_source(url: str, lookup: bool = True) -> dict:
    """Validate a YouTube link and report what can/can't be retrieved.

    No video is downloaded.  Public metadata may be fetched through YouTube's
    official oEmbed endpoint.  ``retrievable`` is always false because no
    authorised YouTube API returns the media stream.
    """
    if not (url or "").strip():
        return _unsupported(url, "Paste a YouTube video link.")

    provider = _provider_for(url)
    if provider is None:
        return _unsupported(url)

    try:
        result: Inspection = provider.inspect(url, lookup=lookup)
    except (RetrievalError, ProviderUnavailable) as e:
        return {
            "ok": False,
            "valid": False,
            "error": str(e),
            "provider": getattr(getattr(provider, "INFO", None), "id", "youtube"),
            "provider_name": getattr(getattr(provider, "INFO", None), "name", "YouTube"),
            "method": getattr(getattr(provider, "INFO", None), "method", "unknown"),
            "retrievable": False,
            "needs_permission": False,
        }
    except Exception as e:
        logger.exception("Unexpected YouTube inspection failure")
        return {
            "ok": False,
            "valid": False,
            "error": f"Couldn't inspect that link: {str(e)[:300]}",
            "provider": "youtube",
            "provider_name": "YouTube",
            "method": "unknown",
            "retrievable": False,
            "needs_permission": False,
        }

    data = result.as_dict()
    # A valid link is one where parsing produced a video id.  ``ok`` stays
    # false because the media file itself is not retrievable.
    data["valid"] = bool((data.get("youtube") or {}).get("video_id"))
    return data


def prepare_import(url: str, permission_confirmed: bool = False) -> Dict[str, str]:
    """Validate a YouTube link; automatic retrieval is always refused.

    Kept so an old client cannot silently create a download job.  The real
    owner path is ``POST /api/upload`` with the Studio/Takeout file and the
    validated YouTube link as ``source_url``.
    """
    provider = _provider_for(url)
    if provider is None:
        raise RetrievalError(UNSUPPORTED_MESSAGE)
    provider.prepare(url, permission_confirmed=permission_confirmed)
    # ``prepare`` always raises for YouTube; this is unreachable.
    raise ProviderUnavailable("YouTube media cannot be retrieved automatically.", provider="youtube")


def provider_catalog() -> List[dict]:
    """Machine-readable capabilities for the UI (YouTube only)."""
    return [provider.catalog() for provider in REGISTRY]


def provider_for(url: str) -> Optional[object]:
    """Small helper for callers that need the provider object."""
    return _provider_for(url)
