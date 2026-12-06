"""Public entry points for URL inspection and import preparation."""

from __future__ import annotations

import logging
from typing import Dict, List

from app.services.retrieval.base import Inspection, ProviderUnavailable, RetrievalError
from app.services.retrieval.providers import REGISTRY
from app.services.sources import url_import as ui

logger = logging.getLogger(__name__)


def _provider_for(url: str):
    """First provider that recognises the link. ``direct`` always matches last."""
    for provider in REGISTRY:
        try:
            if provider.identify(url):
                return provider
        except Exception:  # a provider must never break link checking
            logger.debug("Provider %s identify failed", getattr(provider, "INFO", "?"), exc_info=True)
    return REGISTRY[-1]


def inspect_source(url: str, lookup: bool = True) -> dict:
    """Identify a link and report whether an actual video can be retrieved.

    Never downloads the video.  YouTube is the intentional exception: its
    public metadata is fetched, but ``retrievable`` stays false because no
    official API returns the media stream.
    """
    provider = _provider_for(url)
    try:
        result: Inspection = provider.inspect(url, lookup=lookup)
    except (RetrievalError, ui.UrlImportError) as e:
        return {
            "ok": False,
            "error": str(e),
            "provider": getattr(getattr(provider, "INFO", None), "id", "unknown"),
            "provider_name": getattr(getattr(provider, "INFO", None), "name", "Unknown"),
            "method": getattr(getattr(provider, "INFO", None), "method", "unknown"),
            "retrievable": False,
            "needs_permission": False,
            "licensed_sites": sorted(set(ui.LICENSED_SITES.values())),
        }
    except Exception as e:
        logger.exception("Unexpected source inspection failure")
        return {
            "ok": False,
            "error": f"Couldn't inspect that link: {str(e)[:300]}",
            "provider": "unknown",
            "provider_name": "Unknown",
            "method": "unknown",
            "retrievable": False,
            "needs_permission": False,
        }
    data = result.as_dict()
    data["licensed_sites"] = sorted(set(ui.LICENSED_SITES.values()))
    return data


def prepare_import(url: str, permission_confirmed: bool = False) -> Dict[str, str]:
    """Validate a link and return the URL the downloader should fetch.

    Resolution is provider-specific (Drive/Dropbox direct form, Commons
    redirect, Internet Archive metadata), then the shared classifier checks
    the final URL again.  No download starts here.
    """
    provider = _provider_for(url)
    info = getattr(provider, "INFO", None)
    provider_id = info.id if info else "unknown"
    provider_name = info.name if info else "Unknown"
    method = info.method if info else "unknown"
    try:
        normalised = provider.prepare(url, permission_confirmed=permission_confirmed)
    except ProviderUnavailable:
        raise
    except ui.UrlImportError as e:
        raise RetrievalError(str(e))
    except RetrievalError:
        raise
    except Exception as e:
        logger.exception("Source preparation failed")
        raise RetrievalError(f"Couldn't prepare that link: {str(e)[:300]}")

    try:
        final = ui.classify(normalised)
    except ui.UrlImportError as e:
        raise RetrievalError(str(e))
    if final["kind"] == "own" and not permission_confirmed:
        raise RetrievalError("Confirm that you own this video or have permission to download it")
    return {
        "url": final["url"],
        "host": final["host"],
        "kind": final["kind"],
        "site": final.get("site") or "",
        "provider": provider_id,
        "provider_name": provider_name,
        "method": method,
    }


def provider_catalog() -> List[dict]:
    """Machine-readable list for the UI; no provider claims a dead button."""
    return [provider.catalog() for provider in REGISTRY]
