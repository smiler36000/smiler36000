"""Direct video URL import, with strict safety checks.

Which links are accepted (decided by the user, 2026-12-02):
  * "licensed": sites whose terms allow downloading their files
    (Internet Archive, Wikimedia Commons, NASA image library, Pexels, Pixabay);
  * "own": any other direct link to a video file, ONLY after the user
    confirms they own the video or have permission to download it;
  * video platforms (YouTube, TikTok, Instagram, Facebook, X, Twitch, Vimeo,
    Dailymotion) are always refused. Nothing here downloads from them, and
    no login, cookie, DRM or platform restriction is ever bypassed.

Safety (server-side request forgery protection):
  * https only, port 443, no credentials in the link, no IP-address hosts,
    no local names (localhost, *.local, *.internal ...);
  * the host name is resolved and EVERY address must be on the public
    internet; the connection is then made to that checked address
    (pinned), with the certificate verified for the host name, so DNS
    can't be switched to an internal address in between;
  * redirects are followed manually (at most 5), each hop checked again;
  * environment proxies are ignored; no cookies are sent or stored;
  * size limit (2 GB) before and during the download, free-space check on D:;
  * content type must be a video (or a generic binary type), the first bytes
    must look like MP4/MOV, WebM/MKV, and FFprobe must read the result.
"""

import http.client
import ipaddress
import logging
import os
import re
import shutil
import socket
import ssl
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

logger = logging.getLogger(__name__)

MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 5
CONNECT_TIMEOUT = 15
READ_TIMEOUT = 60             # seconds without any data before giving up
CHUNK = 1024 * 1024
FREE_SPACE_MARGIN = 1024 ** 3  # keep at least 1 GB free on D:
import platform as _platform  # noqa: E402

from app.config import CONTACT_URL  # noqa: E402

# Format asked for by e.g. Wikimedia's User-Agent policy: name/version (contact) library/version
USER_AGENT = (f"ClipPilot/1.0 ({CONTACT_URL + '; ' if CONTACT_URL else ''}local video importer) "
              f"python-http.client/{_platform.python_version()}")

LICENSED_SITES = {
    # host suffix: display name
    "archive.org": "Internet Archive",
    "upload.wikimedia.org": "Wikimedia Commons",
    # A Commons file page is redirected to upload.wikimedia.org; Commons only
    # hosts freely licensed/public-domain media.
    "commons.wikimedia.org": "Wikimedia Commons",
    "images-assets.nasa.gov": "NASA Image and Video Library",
    "pexels.com": "Pexels",
    "pixabay.com": "Pixabay",
}
BLOCKED_PLATFORMS = {
    "youtube.com": "YouTube", "youtu.be": "YouTube", "youtube-nocookie.com": "YouTube",
    "googlevideo.com": "YouTube", "ytimg.com": "YouTube",
    "tiktok.com": "TikTok", "tiktokcdn.com": "TikTok", "tiktokv.com": "TikTok", "tiktokcdn-us.com": "TikTok",
    "instagram.com": "Instagram", "cdninstagram.com": "Instagram",
    "facebook.com": "Facebook", "fb.watch": "Facebook", "fbcdn.net": "Facebook",
    "x.com": "X (Twitter)", "twitter.com": "X (Twitter)", "twimg.com": "X (Twitter)",
    "twitch.tv": "Twitch", "ttvnw.net": "Twitch", "jtvnw.net": "Twitch",
    "vimeo.com": "Vimeo", "vimeocdn.com": "Vimeo",
    "dailymotion.com": "Dailymotion", "dmcdn.net": "Dailymotion",
}
LOCAL_SUFFIXES = ("localhost", "local", "internal", "intranet", "lan", "home", "corp", "arpa",
                  "test", "invalid", "example", "onion", "localdomain")
VIDEO_TYPES = ("video/",)
GENERIC_TYPES = ("application/octet-stream", "binary/octet-stream", "application/mp4",
                 "application/x-matroska", "application/force-download", "application/download")


class UrlImportError(ValueError):
    """Shown to the user as-is."""


class ImportCancelled(Exception):
    pass


def _suffix_match(host: str, table: Dict[str, str]) -> Optional[str]:
    for suffix, name in table.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return None


def normalise_host(raw: Optional[str]) -> str:
    if not raw:
        raise UrlImportError("The link has no host name")
    host = raw.strip().lower().rstrip(".")
    if host.startswith("[") or ":" in host:
        raise UrlImportError("Links to IP addresses aren't accepted; use the site's normal address")
    try:
        ipaddress.ip_address(host)
        raise UrlImportError("Links to IP addresses aren't accepted; use the site's normal address")
    except ValueError:
        pass
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise UrlImportError("The host name isn't valid")
    labels = host.split(".")
    if labels[-1] in LOCAL_SUFFIXES or host in LOCAL_SUFFIXES:
        raise UrlImportError("Links to local or private network addresses aren't accepted")
    if len(labels) < 2 or any(not lab or len(lab) > 63 for lab in labels) or len(host) > 253:
        raise UrlImportError("The host name isn't valid")
    if not all(re.fullmatch(r"[a-z0-9-]+", lab) and not lab.startswith("-") and not lab.endswith("-")
               for lab in labels):
        raise UrlImportError("The host name isn't valid")
    # numeric / hex top-level labels are how IP addresses get disguised (e.g. 0x7f.1)
    if labels[-1].isdigit() or labels[-1].startswith("0x"):
        raise UrlImportError("Links to IP addresses aren't accepted; use the site's normal address")
    if labels[-1] in LOCAL_SUFFIXES or host in LOCAL_SUFFIXES:
        raise UrlImportError("Links to local or private network addresses aren't accepted")
    return host


def share_link_to_direct(url: str) -> str:
    """Official direct-download form of Dropbox / Google Drive share links.

    Handles the normal Drive ``/file/d/<id>/view`` links and the older
    ``open?id=`` / ``uc?id=`` forms.  A Drive ``resourcekey`` is preserved:
    without it Google returns 403 for links created with a resource key.
    """
    import re as _re
    from urllib.parse import parse_qs, urlencode

    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if host in ("www.dropbox.com", "dropbox.com", "drive.google.com", "docs.google.com"):
        if "/drive/folders/" in parts.path or parts.path.startswith("/sh/") or "/scl/fo/" in parts.path:
            raise UrlImportError("That's a link to a folder. Open the folder, share the video file itself, and paste that link.")
        if host == "docs.google.com":
            raise UrlImportError("That's a Google Docs link, not a video. Share the video file from Google Drive instead.")
    if host in ("www.dropbox.com", "dropbox.com"):
        # dl=1 is Dropbox's documented direct-download switch. Keep rlkey/st
        # because newer shared links refuse to resolve without them.
        q = _re.sub(r"(^|&)dl=0", r"\1dl=1", parts.query) if "dl=" in parts.query else (parts.query + "&dl=1" if parts.query else "dl=1")
        return urlunsplit(("https", host, parts.path, q, ""))
    if host == "drive.google.com":
        file_id = None
        m = _re.search(r"/file/d/([A-Za-z0-9_-]{10,})", parts.path)
        if m:
            file_id = m.group(1)
        else:
            qs = parse_qs(parts.query)
            file_id = (qs.get("id") or [None])[0]
        if file_id:
            params = {"id": file_id, "export": "download"}
            resource_key = (parse_qs(parts.query).get("resourcekey") or [None])[0]
            if resource_key:
                params["resourcekey"] = resource_key
            return "https://drive.usercontent.google.com/download?" + urlencode(params)
    if host == "drive.usercontent.google.com":
        # Already the direct endpoint; normalise to https and drop fragments.
        return urlunsplit(("https", host, parts.path, parts.query, ""))
    return url


def classify(url: str) -> Dict[str, Any]:
    """Check a link WITHOUT any network access.
    Returns {"url", "host", "kind": "licensed"|"own", "site"}; raises UrlImportError."""
    url = (url or "").strip()
    if not url:
        raise UrlImportError("Paste a link to a video file")
    url = share_link_to_direct(url)
    if len(url) > MAX_URL_LENGTH:
        raise UrlImportError("The link is too long")
    if any(ord(c) < 33 or ord(c) == 127 for c in url):
        raise UrlImportError("The link contains spaces or control characters")
    parts = urlsplit(url)
    if parts.scheme.lower() == "http":
        raise UrlImportError("Only secure links (https://) are accepted")
    if parts.scheme.lower() != "https":
        raise UrlImportError("Only https:// links to a video file are accepted")
    if "@" in parts.netloc or parts.username or parts.password:
        raise UrlImportError("Links with a user name or password aren't accepted (ClipPilot never logs in to sites)")
    try:
        port = parts.port
    except ValueError:
        raise UrlImportError("The link has an invalid port")
    if port not in (None, 443):
        raise UrlImportError("Only links on the standard https port are accepted")
    host = normalise_host(parts.hostname)
    platform = _suffix_match(host, BLOCKED_PLATFORMS)
    if platform:
        hint = (" YouTube only lets videos be downloaded through its own apps, and its API gives titles and "
                "thumbnails, never the video. For your own video: download it in YouTube Studio, put it in your "
                "Dropbox or Google Drive, and paste that share link here." if platform == "YouTube" else
                " Download the video with the platform's own tools (if it allows that) and upload the file.")
        raise UrlImportError(f"{platform} links can't be imported: its terms don't allow downloading videos "
                             f"this way.{hint}")
    clean = urlunsplit(("https", host, parts.path or "/", parts.query, ""))
    site = _suffix_match(host, LICENSED_SITES)
    return {"url": clean, "host": host, "kind": "licensed" if site else "own", "site": site}


def _is_public(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv6Address) and ip.sixtofour is not None:
        ip = ip.sixtofour
    return (ip.is_global and not ip.is_multicast and not ip.is_reserved and not ip.is_loopback
            and not ip.is_link_local and not ip.is_private and not ip.is_unspecified)


def resolve_public(host: str, resolver: Callable = socket.getaddrinfo) -> List[str]:
    """All addresses of `host`; refuses if ANY of them is not on the public internet."""
    try:
        infos = resolver(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise UrlImportError(f"Couldn't find the site {host} (check the link and your internet connection)")
    addrs = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not _is_public(ip):
            raise UrlImportError("The link points to a local or private network address, which isn't allowed")
        if str(ip) not in addrs:
            addrs.append(str(ip))
    if not addrs:
        raise UrlImportError(f"Couldn't find the site {host}")
    return addrs


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS to a pre-checked IP address; certificate verified for the host name."""

    def __init__(self, host: str, ip: str, timeout: float):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self._pinned_ip = ip

    def connect(self):
        sock = socket.create_connection((self._pinned_ip, 443), timeout=CONNECT_TIMEOUT)
        sock.settimeout(self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def sniff_extension(head: bytes) -> Optional[str]:
    """File type from its first bytes (only formats ClipPilot accepts)."""
    if len(head) >= 12 and head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"):
        brand = head[8:12]
        return ".mov" if brand == b"qt  " or head[4:8] in (b"moov", b"wide") else ".mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm" if b"webm" in head[:64] else ".mkv"
    return None


def _filename_from(resp_headers, url: str) -> str:
    cd = resp_headers.get("Content-Disposition") or ""
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    name = unquote(m.group(1)) if m else unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    name = os.path.basename(name.replace("\\", "/")).strip()
    return re.sub(r"[\x00-\x1f<>:\"|?*]", "", name)[:150] or "video"


def open_video(url: str, allow_own: bool, resolver: Callable = socket.getaddrinfo,
               connection_factory: Callable = _PinnedHTTPSConnection):
    """Follow redirects safely and return (response, connection, final_url, info).
    Every hop is re-checked; the caller must close the connection."""
    first = classify(url)
    if first["kind"] == "own" and not allow_own:
        raise UrlImportError("Confirm that you own this video or have permission to download it")
    current = first["url"]
    hops: List[str] = []
    for _ in range(MAX_REDIRECTS + 1):
        info = classify(current)
        if info["kind"] == "own" and not allow_own:
            raise UrlImportError(f"The link redirected to {info['host']}, which isn't on the free-licence list. "
                                 "Confirm that you have permission to download it.")
        ip = resolve_public(info["host"], resolver)[0]
        parts = urlsplit(current)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        conn = connection_factory(info["host"], ip, READ_TIMEOUT)
        try:
            conn.request("GET", path, headers={"User-Agent": USER_AGENT, "Accept": "video/*,*/*;q=0.1",
                                               "Accept-Encoding": "identity", "Connection": "close"})
            resp = conn.getresponse()
        except (OSError, http.client.HTTPException, ssl.SSLError) as e:
            conn.close()
            raise UrlImportError(f"Couldn't connect to {info['host']}: {e}")
        if resp.status in (301, 302, 303, 307, 308):
            loc = resp.getheader("Location")
            conn.close()
            if not loc:
                raise UrlImportError("The site sent a redirect without a destination")
            hops.append(info["host"])
            current = urljoin(current, loc)
            continue
        if resp.status == 200:
            ctype = (resp.getheader("Content-Type") or "").lower()
            if "text/html" in ctype and _is_share_host(info["host"]):
                page = resp.read(300_000).decode("utf-8", "replace")
                conn.close()
                nxt = _share_page_next(info["host"], page, current)   # raises a clear error if not usable
                hops.append(info["host"])
                current = nxt
                continue
            return resp, conn, current, {**first, "final_host": info["host"], "redirects": hops}
        retry_after = (resp.getheader("Retry-After") or "").strip()
        conn.close()
        if resp.status in (401, 403):
            raise UrlImportError("The site refused the download (it may need a login, which ClipPilot doesn't do)")
        if resp.status == 404:
            raise UrlImportError("The site says this file doesn't exist (404)")
        if resp.status == 429:
            wait = f" It asks to wait {retry_after} seconds." if retry_after.isdigit() else ""
            raise UrlImportError(f"The site is limiting downloads right now (429).{wait} Try again later; "
                                 "ClipPilot doesn't try to get around a site's limits.")
        raise UrlImportError(f"The site answered with an error ({resp.status})")
    raise UrlImportError("Too many redirects")


def _is_share_host(host: str) -> bool:
    # Use a dot boundary: notgoogle.com must not be treated as Google.
    return _suffix_match(host, {
        "google.com": "Google",
        "dropbox.com": "Dropbox",
        "dropboxusercontent.com": "Dropbox",
    }) is not None


def _share_page_next(host: str, page: str, current: str) -> str:
    """A Drive/Dropbox web page came back instead of the file. Either it is
    Google Drive's "can't scan for viruses" page for a large file (follow its
    own "Download anyway" form, as a person would), or the file isn't shared.
    Returns the next URL or raises a clear UrlImportError."""
    import html as _html
    if host.endswith("google.com"):
        if host.startswith("accounts.") or "ServiceLogin" in page or "accounts.google.com/v3/signin" in page:
            raise UrlImportError("Google Drive asked for a sign-in: the file isn't shared publicly. In Drive, choose Share → "
                                 "General access → 'Anyone with the link' (Viewer), then paste the link again.")
        form = re.search(r'<form[^>]*id="download-form"[^>]*action="([^"]+)"[^>]*>(.*?)</form>', page, re.S | re.I)
        if form:
            action = _html.unescape(form.group(1))
            fields = re.findall(r'<input[^>]*type="hidden"[^>]*name="([^"]+)"[^>]*value="([^"]*)"', form.group(2), re.I)
            action_host = (urlsplit(action).hostname or "").lower()
            if not (action_host == "google.com" or action_host.endswith(".google.com")):
                raise UrlImportError("Google Drive returned an unexpected page")
            from urllib.parse import urlencode
            return action + ("&" if "?" in action else "?") + urlencode([(k, _html.unescape(v)) for k, v in fields])
        if "quota" in page.lower() and "exceeded" in page.lower():
            raise UrlImportError("Google Drive says this file's download limit was reached (too many downloads in 24 h). "
                                 "Try again later or ask the owner for a fresh copy.")
        raise UrlImportError("Google Drive didn't return the video. Check that the link is to a video file shared with "
                             "'Anyone with the link'.")
    raise UrlImportError("Dropbox showed a web page instead of the video: the link may be expired, private, or a folder. "
                         "Create a new share link for the video file itself.")


def check_headers(resp, max_bytes: int, free_dir: str) -> Tuple[Optional[int], str]:
    ctype = (resp.getheader("Content-Type") or "").split(";")[0].strip().lower()
    if not (ctype.startswith(VIDEO_TYPES) or ctype in GENERIC_TYPES or ctype == ""):
        if ctype.startswith("text/html"):
            raise UrlImportError("The link opens a web page, not a video file. Use a direct link to the file "
                                 "(it usually ends in .mp4 or .webm).")
        raise UrlImportError(f"The link isn't a video file (the site says it's {ctype})")
    enc = (resp.getheader("Content-Encoding") or "identity").lower()
    if enc not in ("identity", ""):
        raise UrlImportError("The site sent a compressed response, which isn't supported for videos")
    length = resp.getheader("Content-Length")
    size = int(length) if length and length.isdigit() else None
    if size is not None and size > max_bytes:
        raise UrlImportError(f"The video is too large ({size / 1024 ** 3:.1f} GB; the limit is "
                             f"{max_bytes / 1024 ** 3:.0f} GB)")
    free = shutil.disk_usage(free_dir).free
    if size is not None and free - size < FREE_SPACE_MARGIN:
        raise UrlImportError("Not enough free space on the storage drive for this video")
    return size, ctype


def download(resp, part_path: str, max_bytes: int, expected: Optional[int],
             on_progress: Optional[Callable[[int, Optional[int]], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None) -> Tuple[int, str]:
    """Stream the body to part_path. Returns (bytes, extension from the file signature)."""
    got = 0
    ext = None
    last = 0.0
    with open(part_path, "wb") as out:
        while True:
            if cancelled and cancelled():
                raise ImportCancelled()
            try:
                chunk = resp.read(CHUNK)
            except (OSError, http.client.HTTPException) as e:
                raise UrlImportError(f"The download was interrupted: {e}")
            if not chunk:
                break
            if ext is None:
                ext = sniff_extension(chunk[:64])
                if ext is None:
                    raise UrlImportError("The file isn't an MP4, MOV, MKV or WebM video")
            got += len(chunk)
            if got > max_bytes:
                raise UrlImportError(f"The video is larger than the {max_bytes / 1024 ** 3:.0f} GB limit")
            out.write(chunk)
            now = time.monotonic()
            if on_progress and now - last > 1.0:
                last = now
                on_progress(got, expected)
    if got == 0:
        raise UrlImportError("The site sent an empty file")
    if expected is not None and got < expected:
        raise UrlImportError(f"The download stopped early ({got} of {expected} bytes)")
    return got, ext
