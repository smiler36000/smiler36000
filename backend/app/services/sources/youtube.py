"""YouTube retrieval module: link validation, public metadata and owner routes.

YouTube is the only supported source.  ClipPilot AI does **not** download
video/audio from YouTube:

  * it checks that a link points to a single YouTube video and extracts its ID;
  * it looks up the public title/channel through YouTube's official oEmbed
    endpoint (JSON metadata only: no media is requested);
  * it builds links to YouTube Studio / Google Takeout, the only authorised
    ways an owner may obtain their own upload.

When the owner has downloaded their own file through one of those official
routes, the user selects it locally and the normal upload/FFprobe/Whisper
pipeline runs.  The validated YouTube link is stored on the project as a
reference.  Metadata or thumbnails are never treated as the video file.

Network failures, rate limits and unavailable videos are reported honestly
instead of being hidden or worked around.
"""

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

logger = logging.getLogger(__name__)

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
          "youtube-nocookie.com", "www.youtube-nocookie.com"}   # privacy-enhanced embeds
_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}

OEMBED_URL = "https://www.youtube.com/oembed"
OEMBED_TIMEOUT = 6  # seconds per attempt
OEMBED_ATTEMPTS = 3  # transient failures (429 / 5xx / network) are retried
OEMBED_BACKOFF = 1.0  # seconds; grows linearly between attempts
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
    host = (parts.hostname or "").lower().rstrip(".")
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


def _oembed_once(watch_url: str) -> dict:
    """One oEmbed request. Raises on transport/HTTP errors so the caller can
    decide whether the failure is retryable."""
    q = urllib.parse.urlencode({"url": watch_url, "format": "json"})
    req = urllib.request.Request(f"{OEMBED_URL}?{q}", headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=OEMBED_TIMEOUT) as r:
        return json.loads(r.read(64 * 1024).decode("utf-8", errors="replace"))


def fetch_oembed(video_id: str) -> dict:
    """Public title/channel via YouTube's official oEmbed endpoint. Never raises.

    Returns {"status": ok|private_or_restricted|not_found|unavailable,
             "title", "author_name", "author_url", "message", "attempts"}.
    Only JSON metadata is requested; no media is downloaded.

    Transient failures (HTTP 429, 5xx, timeouts, DNS) are retried a few
    times with a short backoff.  A 4xx answer means the video is private,
    restricted or gone and is not retried.  ClipPilot does not try to get
    around YouTube's rate limits or access controls.
    """
    with _cache_lock:
        if video_id in _cache:
            return _cache[video_id]

    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    result = {"status": "unavailable", "title": None, "author_name": None,
              "author_url": None, "message": None, "attempts": 0}
    last_error: Optional[Exception] = None

    for attempt in range(1, OEMBED_ATTEMPTS + 1):
        result["attempts"] = attempt
        try:
            data = _oembed_once(watch_url)
        except urllib.error.HTTPError as e:
            last_error = e
            if e.code in (401, 403):
                result.update(
                    status="private_or_restricted",
                    message="YouTube didn't share details for this video (it may be private or restricted). "
                            "If you own it, download it in YouTube Studio or Google Takeout and choose that file.",
                )
                break
            if e.code in (400, 404):
                result.update(
                    status="not_found",
                    message="YouTube says this video doesn't exist or was removed. "
                            "If you have your own copy, choose that file instead.",
                )
                break
            # 429 / 5xx: transient, retry with backoff
            if attempt < OEMBED_ATTEMPTS:
                time.sleep(OEMBED_BACKOFF * attempt)
                continue
            wait = ""
            retry_after = (e.headers.get("Retry-After") or "").strip() if e.headers else ""
            if retry_after.isdigit():
                wait = f" YouTube asked to wait {retry_after} seconds."
            result["message"] = f"YouTube is limiting metadata lookups right now (HTTP {e.code}).{wait} " \
                                "Try again later; ClipPilot doesn't bypass YouTube's limits."
            break
        except Exception as e:  # offline, DNS, timeout, bad JSON...
            last_error = e
            if attempt < OEMBED_ATTEMPTS:
                time.sleep(OEMBED_BACKOFF * attempt)
                continue
            logger.info(f"oEmbed lookup unavailable for {video_id}: {e}")
            result["message"] = "Couldn't reach YouTube to look up the title (offline or network problem). " \
                                "You can still choose a file you downloaded yourself."
            break
        else:
            result.update(
                status="ok",
                title=(data.get("title") or None),
                author_name=(data.get("author_name") or None),
                author_url=(data.get("author_url") or None),
            )
            break

    if last_error is not None:
        logger.debug(f"oEmbed lookup for {video_id} ended after {result['attempts']} attempt(s): {last_error!r}")

    # Cache definite answers; retry network/rate-limit failures next time
    if result["status"] != "unavailable":
        with _cache_lock:
            if len(_cache) > 200:
                _cache.clear()
            _cache[video_id] = result
    return result
