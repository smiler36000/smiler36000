"""Google OAuth 2.0 (web server flow) and the YouTube Data API v3 calls
ClipPilot uses. Official endpoints only:

  https://accounts.google.com/o/oauth2/v2/auth       authorization
  https://oauth2.googleapis.com/token                code exchange, refresh
  https://oauth2.googleapis.com/revoke               disconnect
  https://www.googleapis.com/youtube/v3/channels     channel name and avatar
  https://www.googleapis.com/youtube/v3/videos       status after upload
  https://www.googleapis.com/upload/youtube/v3/videos               resumable upload
  https://www.googleapis.com/upload/youtube/v3/thumbnails/set      custom thumbnail

Access tokens, refresh tokens and session addresses are never logged.
Tests replace the network with httpx2.MockTransport via set_transport().
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlencode

import httpx2

from app import config

logger = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3"
SCOPE_UPLOAD = "https://www.googleapis.com/auth/youtube.upload"
SCOPE_READONLY = "https://www.googleapis.com/auth/youtube.readonly"
SCOPES = [SCOPE_UPLOAD, SCOPE_READONLY]
CHUNK = 8 * 1024 * 1024            # multiple of 256 KiB, as the resumable protocol requires
RETRY_STATUSES = (500, 502, 503, 504)

_transport: Optional[httpx2.BaseTransport] = None


def set_transport(transport: Optional[httpx2.BaseTransport]) -> None:
    """Tests: route every Google call through a fake transport."""
    global _transport
    _transport = transport


def _client(timeout: float = 60.0) -> httpx2.Client:
    return httpx2.Client(transport=_transport, timeout=timeout, follow_redirects=False)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- errors

class GoogleError(Exception):
    """A Google call failed. `message` is safe to show to the user."""

    def __init__(self, message: str, status: int = 0, reason: str = "", transient: bool = False):
        super().__init__(message)
        self.status = status
        self.reason = reason
        self.transient = transient


class ReconnectNeeded(GoogleError):
    pass


FRIENDLY = {
    "quotaExceeded": "Google's daily YouTube API quota for this app is used up. It resets at midnight Pacific Time.",
    "uploadLimitExceeded": "YouTube's upload limit for this channel or app was reached. Publish again after it resets (midnight Pacific Time).",
    "rateLimitExceeded": "YouTube asked ClipPilot to slow down (temporary). It will try again.",
    "userRateLimitExceeded": "YouTube asked ClipPilot to slow down (temporary). It will try again.",
    "youtubeSignupRequired": "This Google account has no YouTube channel yet. Create a channel on youtube.com, then connect again.",
    "forbidden": "YouTube refused this request for the connected channel.",
    "insufficientPermissions": "ClipPilot wasn't given permission to upload. Disconnect and connect YouTube again.",
    "invalidCategoryId": "YouTube doesn't accept that category for this channel. Pick another category.",
    "invalidTitle": "YouTube rejected the title (empty, too long, or contains < or >).",
    "invalidDescription": "YouTube rejected the description (too long, or contains < or >).",
    "invalidTags": "YouTube rejected the tags (too long all together, or invalid characters).",
    "invalidVideoMetadata": "YouTube rejected the video details.",
    "mediaBodyRequired": "The video file was empty.",
    "invalidImage": "YouTube rejected the thumbnail image.",
    "uploadTooLarge": "The file is larger than YouTube allows.",
    "videoNotFound": "YouTube can't find that video any more (deleted on YouTube?).",
    "invalid_grant": "YouTube access for this channel has expired or was revoked. Connect YouTube again.",
    "invalid_client": "Google rejected ClipPilot's OAuth client id/secret. Check CLIPPILOT_GOOGLE_CLIENT_ID and _SECRET.",
    "redirect_uri_mismatch": "The redirect URI isn't registered for this OAuth client in Google Cloud Console.",
}


def error_from(resp: httpx2.Response, what: str) -> GoogleError:
    reason, detail = "", ""
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001
        body = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or "")
            errs = err.get("errors") or []
            if errs and isinstance(errs[0], dict):
                reason = str(errs[0].get("reason") or "")
            if not reason:
                for d in err.get("details") or []:
                    if isinstance(d, dict) and d.get("reason"):
                        reason = str(d["reason"])
                        break
        elif isinstance(err, str):                     # OAuth endpoints
            reason, detail = err, str(body.get("error_description") or "")
    transient = resp.status_code in RETRY_STATUSES or reason in ("rateLimitExceeded", "userRateLimitExceeded",
                                                                 "backendError", "internalError")
    msg = FRIENDLY.get(reason)
    if msg is None:
        msg = f"{what} failed: YouTube answered {resp.status_code}" + (f" ({reason})" if reason else "") + \
              (f": {detail[:200]}" if detail else "")
    if transient and "temporar" not in msg:
        msg += " (temporary problem at YouTube; will try again)"
    reconnect = reason == "invalid_grant" or (resp.status_code == 401 and reason not in ("invalid_client",))
    if reconnect and reason != "invalid_grant":
        msg = "YouTube no longer accepts ClipPilot's access (revoked?). Connect YouTube again."
    cls = ReconnectNeeded if reconnect else GoogleError
    return cls(msg, resp.status_code, reason, transient)


def network_error(e: Exception, what: str) -> GoogleError:
    return GoogleError(f"{what}: network connection problem ({type(e).__name__}); temporary, will try again.",
                       0, "network", True)


# ---------------------------------------------------------------- OAuth

def configured() -> bool:
    return bool(config.GOOGLE_CLIENT_ID and config.GOOGLE_CLIENT_SECRET)


def redirect_uri() -> str:
    return config.PUBLIC_URL + config.YOUTUBE_REDIRECT_PATH


def authorization_url(state: str) -> str:
    q = {
        "client_id": config.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",          # a refresh token, so uploads work later
        "prompt": "consent",               # Google only returns a refresh token on consent
        "include_granted_scopes": "true",
        "state": state,
    }
    return AUTH_URL + "?" + urlencode(q)


def _token_post(data: Dict[str, str], what: str) -> Dict[str, Any]:
    try:
        with _client(30) as c:
            r = c.post(TOKEN_URL, data=data)
    except httpx2.TransportError as e:
        raise network_error(e, what)
    if r.status_code != 200:
        raise error_from(r, what)
    return r.json()


def exchange_code(code: str) -> Dict[str, Any]:
    return _token_post({"code": code, "client_id": config.GOOGLE_CLIENT_ID,
                        "client_secret": config.GOOGLE_CLIENT_SECRET, "redirect_uri": redirect_uri(),
                        "grant_type": "authorization_code"}, "Connecting YouTube")


def refresh(refresh_token: str) -> Dict[str, Any]:
    return _token_post({"refresh_token": refresh_token, "client_id": config.GOOGLE_CLIENT_ID,
                        "client_secret": config.GOOGLE_CLIENT_SECRET, "grant_type": "refresh_token"},
                       "Refreshing YouTube access")


def revoke(token: str) -> bool:
    try:
        with _client(20) as c:
            r = c.post(REVOKE_URL, data={"token": token})
        return r.status_code == 200
    except httpx2.TransportError:
        return False


def _auth(access: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {access}"}


def my_channel(access: str) -> Dict[str, Optional[str]]:
    try:
        with _client(30) as c:
            r = c.get(f"{API}/channels", params={"part": "snippet", "mine": "true"}, headers=_auth(access))
    except httpx2.TransportError as e:
        raise network_error(e, "Reading your channel")
    if r.status_code != 200:
        raise error_from(r, "Reading your channel")
    items = r.json().get("items") or []
    if not items:
        raise GoogleError(FRIENDLY["youtubeSignupRequired"], 200, "youtubeSignupRequired")
    sn = items[0].get("snippet") or {}
    thumbs = sn.get("thumbnails") or {}
    thumb = (thumbs.get("default") or thumbs.get("medium") or {}).get("url")
    return {"id": items[0].get("id"), "title": sn.get("title"), "thumbnail": thumb}


def access_token(db, conn) -> str:
    """A valid access token for this connection, refreshing it if needed."""
    from app.services.youtube import crypto
    if conn.status == "disconnected" or not conn.refresh_token_enc:
        raise ReconnectNeeded("YouTube is not connected. Connect your channel again.", 0, "disconnected")
    exp = conn.access_expires_at
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if conn.access_token_enc and exp and exp - utcnow() > timedelta(seconds=120):
        return crypto.decrypt(conn.access_token_enc)
    try:
        tok = refresh(crypto.decrypt(conn.refresh_token_enc))
    except ReconnectNeeded as e:
        conn.status, conn.message = "needs_reconnect", str(e)
        conn.access_token_enc, conn.access_expires_at = None, None
        db.commit()
        raise
    conn.access_token_enc = crypto.encrypt(tok["access_token"])
    conn.access_expires_at = utcnow() + timedelta(seconds=int(tok.get("expires_in") or 3600))
    if tok.get("refresh_token"):
        conn.refresh_token_enc = crypto.encrypt(tok["refresh_token"])
    db.commit()
    return tok["access_token"]


# ---------------------------------------------------------------- uploads

def start_session(access: str, resource: Dict[str, Any], size: int, mime: str = "video/mp4") -> str:
    try:
        with _client(60) as c:
            r = c.post(f"{UPLOAD_API}/videos", params={"uploadType": "resumable", "part": "snippet,status"},
                       headers={**_auth(access), "Content-Type": "application/json; charset=UTF-8",
                                "X-Upload-Content-Length": str(size), "X-Upload-Content-Type": mime},
                       content=json.dumps(resource).encode("utf-8"))
    except httpx2.TransportError as e:
        raise network_error(e, "Starting the upload")
    if r.status_code != 200 or not r.headers.get("location"):
        raise error_from(r, "Starting the upload")
    return r.headers["location"]


def _next_byte(resp: httpx2.Response) -> int:
    rng = resp.headers.get("range")            # "bytes=0-999999"
    if not rng:
        return 0
    try:
        return int(rng.split("-")[-1]) + 1
    except ValueError:
        return 0


def query_session(access: str, uri: str, size: int) -> Tuple[str, Any]:
    """("done", video) | ("partial", next byte) | ("expired", None)"""
    try:
        with _client(60) as c:
            r = c.put(uri, headers={**_auth(access), "Content-Length": "0", "Content-Range": f"bytes */{size}"})
    except httpx2.TransportError as e:
        raise network_error(e, "Checking the interrupted upload")
    if r.status_code in (200, 201):
        return "done", r.json()
    if r.status_code == 308:
        return "partial", _next_byte(r)
    if r.status_code in (404, 410):
        return "expired", None
    raise error_from(r, "Checking the interrupted upload")


def put_chunk(access: str, uri: str, data: bytes, start: int, size: int, mime: str = "video/mp4") -> Tuple[str, Any]:
    end = start + len(data) - 1
    try:
        with _client(300) as c:
            r = c.put(uri, headers={**_auth(access), "Content-Type": mime, "Content-Length": str(len(data)),
                                    "Content-Range": f"bytes {start}-{end}/{size}"}, content=data)
    except httpx2.TransportError as e:
        raise network_error(e, "Uploading the video")
    if r.status_code in (200, 201):
        return "done", r.json()
    if r.status_code == 308:
        return "partial", _next_byte(r)
    if r.status_code in (404, 410):
        return "expired", None
    raise error_from(r, "Uploading the video")


def set_thumbnail(access: str, video_id: str, data: bytes, mime: str) -> Dict[str, Any]:
    try:
        with _client(120) as c:
            r = c.post(f"{UPLOAD_API}/thumbnails/set", params={"videoId": video_id, "uploadType": "media"},
                       headers={**_auth(access), "Content-Type": mime}, content=data)
    except httpx2.TransportError as e:
        raise network_error(e, "Uploading the thumbnail")
    if r.status_code != 200:
        err = error_from(r, "Uploading the thumbnail")
        if r.status_code == 403 and err.reason == "forbidden":
            err = GoogleError("YouTube refused the custom thumbnail. Custom thumbnails need a channel with "
                              "verified features (phone verification on youtube.com/verify).", 403, "forbidden")
        raise err
    return r.json()


def video_status(access: str, video_id: str) -> Optional[Dict[str, Any]]:
    try:
        with _client(30) as c:
            r = c.get(f"{API}/videos", params={"part": "status,processingDetails", "id": video_id},
                      headers=_auth(access))
    except httpx2.TransportError as e:
        raise network_error(e, "Checking the video on YouTube")
    if r.status_code != 200:
        raise error_from(r, "Checking the video on YouTube")
    items = r.json().get("items") or []
    return items[0] if items else None
