"""Who may import videos from links (YouTube) - server mode only.

CLIPPILOT_URL_IMPORT = admin (server default) | everyone | off.
Desktop mode: always allowed, as before.

Why admin-only by default: YouTube usually refuses downloads from cloud
servers, and a public service fetching other people's videos is a
copyright and terms risk for the person running it. Uploading files
works for everyone."""

from contextvars import ContextVar
from typing import Optional

from app import config

_is_admin: ContextVar[Optional[bool]] = ContextVar("clippilot_is_admin", default=None)


class UrlImportBlocked(Exception):
    pass


def set_request_admin(is_admin: Optional[bool]) -> None:
    _is_admin.set(is_admin)


def check_url_import() -> None:
    if not config.AUTH_ENABLED or config.URL_IMPORT == "everyone":
        return
    if config.URL_IMPORT == "off":
        raise UrlImportBlocked("Importing from links is turned off on this server. Upload the video file instead.")
    if not _is_admin.get():
        raise UrlImportBlocked("On this server only the administrator can import from YouTube links. "
                               "Upload the video file instead.")


def url_import_status() -> dict:
    try:
        check_url_import()
        return {"allowed": True, "message": None}
    except UrlImportBlocked as e:
        return {"allowed": False, "message": str(e)}
