"""Shared types for the video-retrieval provider layer."""

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


class RetrievalError(ValueError):
    """A user-facing retrieval problem (unsupported page, permission, ...)."""


class ProviderUnavailable(RetrievalError):
    """The provider is recognised but cannot return an actual video file."""

    def __init__(self, message: str, *, provider: str, details: Optional[dict] = None):
        super().__init__(message)
        self.provider = provider
        self.details = details or {}


@dataclass(frozen=True)
class ProviderInfo:
    """What a provider can/can't do, used by the UI and the API catalogue."""

    id: str
    name: str
    method: str
    retrievable: bool
    description: str
    examples: tuple = field(default_factory=tuple)


@dataclass
class Inspection:
    """Result of looking at a link without downloading it."""

    provider: str
    provider_name: str
    method: str
    retrievable: bool
    url: str
    host: str
    kind: str = "own"                 # licensed | own (matches the old API)
    site: Optional[str] = None
    needs_permission: bool = False
    message: Optional[str] = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    details: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict:
        data = {
            "ok": self.error is None and self.retrievable,
            "error": self.error,
            "provider": self.provider,
            "provider_name": self.provider_name,
            "method": self.method,
            "retrievable": self.retrievable,
            "url": self.url,
            "host": self.host,
            "kind": self.kind,
            "site": self.site,
            "needs_permission": self.needs_permission,
            "message": self.message,
            **self.details,
        }
        if self.metadata:
            data["metadata"] = self.metadata
        return data
