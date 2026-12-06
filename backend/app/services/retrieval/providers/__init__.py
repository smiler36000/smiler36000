"""Provider registry — YouTube only.

ClipPilot accepts one kind of URL: a single YouTube video.  Non-YouTube
links are rejected with a clear message.  The registry keeps the provider
interface so the API and UI have one place to ask about capabilities.
"""

from app.services.retrieval.providers import youtube

REGISTRY = (youtube,)

__all__ = ["REGISTRY"]
