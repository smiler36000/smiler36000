"""YouTube link helpers: validation and public metadata only.

ClipPilot AI does NOT download from YouTube. This module:
  * checks that a link points to a single YouTube video and extracts its ID
  * optionally looks up the public title/channel through YouTube's official
    oEmbed endpoint (JSON metadata only: no video or audio is requested)
  * builds links to YouTube Studio / Google Takeout, where the owner can
    download their own video through YouTube's permitted methods

The user then selects the downloaded file, which goes through the normal
upload pipeline; the YouTube link is stored on the project as a reference.
"""

import json
import logging
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}

OEMBED_URL = "https://www.youtube.com/oembed"
OEMBED_TIMEOUT = 6  # seconds
# Generic client name: no personal details are sent with the lookup
_USER_AGENT = "ClipPilotAI/0.3 (local video clipper; metadata lookup)"


class YouTubeLinkError(ValueError):
    """The link is not a single YouTube video. Message is user-facing."""


def parse_youtube_url(url: str) -> dict:
    """Validate a YouTube link and return its video ID and canonical URL.

    Accepts watch?v=, youtu.be/, /shorts/, /live/ and /embed/ links for one
    video. Rejects playlists, channels, search pages and other sites.
    Raises YouTubeLinkError with a message suitable for the user.
    """
    raw = (url or "").strip()
    if not raw:
        raise YouTubeLinkError("Paste a YouTube video link.")
    if len(raw) > 500:
        raise YouTubeLinkError("That link is too long to be a YouTube video link.")
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urllib.parse.urlsplit(raw)
    except ValueError:
        raise YouTubeLinkError("That doesn't look like a valid link.")
    if parts.scheme not in ("http", "https"):
        raise YouTubeLinkError("Only http(s) YouTube links are supported.")
    host = (parts.hostname or "").lower()
    path = parts.path.rstrip("/")
    query = urllib.parse.parse_qs(parts.query)

    video_id: Optional[str] = None
    if host in _SHORT_HOSTS:
        video_id = path.lstrip("/").split("/")[0] or None
    elif host in _HOSTS:
        if path == "/watch":
            video_id = (query.get("v") or [None])[0]
        else:
            m = re.match(r"^/(shorts|live|embed|v)/([^/]+)$", path)
            if m:
                video_id = m.group(2)
            elif path.startswith("/playlist"):
                raise YouTubeLinkError(
                    "That's a playlist link. Open one video in the playlist and copy its link."
                )
            elif re.match(r"^/(@|channel/|c/|user/)", path) or path == "":
                raise YouTubeLinkError(
                    "That's a channel or home page link. Paste the link of a single video."
                )
    else:
        raise YouTubeLinkError("That isn't a YouTube link (youtube.com or youtu.be).")

    if not video_id or not _VIDEO_ID.match(video_id):
        raise YouTubeLinkError("Couldn't find a valid video ID in that link.")

    return {
        "video_id": video_id,
        "canonical_url": f"https://www.youtube.com/watch?v={video_id}",
        "is_short": path.startswith("/shorts"),
        "playlist_ignored": "list" in query,
    }


def official_download_links(video_id: str) -> dict:
    """Links to YouTube's permitted download methods for the video's owner.
    Help pages verified 2026-12-01 (answer/56100: Studio download;
    accounts answer/3024190: Google Takeout)."""
    return {
        # Opens this video in YouTube Studio; YouTube decides who may access it
        "studio_video": f"https://studio.youtube.com/video/{video_id}/edit",
        "studio_content": "https://studio.youtube.com/",
        "takeout": "https://takeout.google.com/",
        "help_studio_download": "https://support.google.com/youtube/answer/56100",
        "help_takeout": "https://support.google.com/accounts/answer/3024190",
    }


_cache: dict = {}
_cache_lock = threading.Lock()


def fetch_oembed(video_id: str) -> dict:
    """Public title/channel via YouTube oEmbed. Never raises.

    Returns {"status": ok|private_or_restricted|not_found|unavailable,
             "title", "author_name", "author_url", "message"}.
    The request asks only for JSON metadata; no media is downloaded.
    """
    with _cache_lock:
        if video_id in _cache:
            return _cache[video_id]

    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    q = urllib.parse.urlencode({"url": watch_url, "format": "json"})
    req = urllib.request.Request(f"{OEMBED_URL}?{q}", headers={"User-Agent": _USER_AGENT})
    result = {"status": "unavailable", "title": None, "author_name": None, "author_url": None, "message": None}
    try:
        with urllib.request.urlopen(req, timeout=OEMBED_TIMEOUT) as r:
            data = json.loads(r.read(64 * 1024).decode("utf-8", errors="replace"))
        result.update(
            status="ok",
            title=(data.get("title") or None),
            author_name=(data.get("author_name") or None),
            author_url=(data.get("author_url") or None),
        )
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            result.update(status="private_or_restricted",
                          message="YouTube didn't share details for this video (it may be private or restricted). You can still import your own downloaded file.")
        elif e.code in (400, 404):
            result.update(status="not_found",
                          message="YouTube says this video doesn't exist or was removed. You can still import a file you already have.")
        else:
            result["message"] = f"YouTube metadata lookup failed (HTTP {e.code}). You can still import your file."
    except Exception as e:  # offline, DNS, timeout, bad JSON...
        logger.info(f"oEmbed lookup unavailable for {video_id}: {e}")
        result["message"] = "Couldn't reach YouTube to look up the title (offline?). You can still import your file."

    # Cache definite answers; retry network failures next time
    if result["status"] != "unavailable":
        with _cache_lock:
            if len(_cache) > 200:
                _cache.clear()
            _cache[video_id] = result
    return result
