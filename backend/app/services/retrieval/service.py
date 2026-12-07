"""Public entry points for YouTube link inspection and import preparation.

ClipPilot is YouTube-only.  ``inspect_source`` validates a single YouTube
video and reports its public details and whether it can be retrieved (no
media is downloaded).  ``prepare_import`` validates the link and the user's
permission confirmation for the yt-dlp download job.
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

    No video is downloaded; yt-dlp reads the public details only.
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
    data["valid"] = bool((data.get("youtube") or {}).get("valid"))
    return data


def prepare_import(url: str, permission_confirmed: bool = False) -> Dict[str, str]:
    """Validate a YouTube link for the download job.  No download starts here."""
    provider = _provider_for(url)
    if provider is None:
        raise RetrievalError(UNSUPPORTED_MESSAGE)
    canonical = provider.prepare(url, permission_confirmed=permission_confirmed)
    return {
        "url": canonical,
        "host": "www.youtube.com",
        "kind": "own",
        "site": "YouTube",
        "provider": provider.INFO.id,
        "provider_name": provider.INFO.name,
        "method": provider.INFO.method,
    }


def provider_catalog() -> List[dict]:
    """Machine-readable capabilities for the UI (YouTube only)."""
    return [provider.catalog() for provider in REGISTRY]


def provider_for(url: str) -> Optional[object]:
    """Small helper for callers that need the provider object."""
    return _provider_for(url)
