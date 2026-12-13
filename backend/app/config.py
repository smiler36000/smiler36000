"""Configuration module for ClipPilot AI.

Central configuration for FFmpeg/FFprobe paths, storage locations,
and other application settings.

Paths are resolved in this order:
  1. Environment variables (or a `.env` file in the project root)
  2. Defaults computed from where the project folder lives, so the
     project keeps working if its parent folder is renamed or moved.

Default layout (relative to the project root `ClipPilot AI`):
  ../ClipPilotAI/tools/ffmpeg/ffmpeg-master-latest-win64-lgpl/bin/  FFmpeg + FFprobe
  ../ClipPilotData/{uploads,temp,exports,models}                   app data
  backend/app/database.db                                          SQLite DB

Everything stays on the drive that holds the project (D:). Temporary
files and AI model downloads are redirected there as well, so nothing
large is written to C:.
"""

import os
import shutil
import logging
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# ============================================================
# Project root and .env loading
# ============================================================
# backend/app/config.py -> parents[2] is the project root ("ClipPilot AI")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"

try:
    from dotenv import load_dotenv

    # Real environment variables win over values in .env
    load_dotenv(PROJECT_ROOT / ".env", override=False)
except ImportError:  # python-dotenv is optional
    pass


def _env_path(name: str, default: Path) -> Path:
    """Return a Path from an environment variable, or the default."""
    value = os.environ.get(name, "").strip().strip('"')
    return Path(value).expanduser().resolve() if value else default


# ============================================================
# FFmpeg / FFprobe Configuration
# ============================================================
# Locally installed FFmpeg - no global install or PATH change needed.
_DEFAULT_FFMPEG_BIN = (
    PROJECT_ROOT.parent / "ClipPilotAI" / "tools" / "ffmpeg"
    / "ffmpeg-master-latest-win64-lgpl" / "bin"
)
IS_WINDOWS = os.name == "nt"
EXE = ".exe" if IS_WINDOWS else ""        # program file names: ffmpeg.exe on Windows, ffmpeg on Linux


def _tool(env_name: str, bundled: Path, program: str) -> Path:
    """A program from its environment variable, else the copy in tools/,
    else the system one on PATH (e.g. /usr/bin/ffmpeg on a Linux server)."""
    if os.environ.get(env_name, "").strip():
        return _env_path(env_name, bundled)
    if bundled.is_file():
        return bundled
    found = shutil.which(program)
    return Path(found) if found else bundled


FFMPEG_BIN_DIR = _env_path("CLIPPILOT_FFMPEG_DIR", _DEFAULT_FFMPEG_BIN)
FFMPEG_EXE = _tool("CLIPPILOT_FFMPEG", FFMPEG_BIN_DIR / f"ffmpeg{EXE}", "ffmpeg")
FFPROBE_EXE = _tool("CLIPPILOT_FFPROBE", FFMPEG_BIN_DIR / f"ffprobe{EXE}", "ffprobe")


def _validate_executables_on_import():
    """Fail fast with a clear message if FFmpeg or FFprobe is missing."""
    missing = [
        f"  {label}: {path}"
        for label, path in (("FFmpeg", FFMPEG_EXE), ("FFprobe", FFPROBE_EXE))
        if not path.is_file()
    ]
    if missing:
        raise RuntimeError(
            "ClipPilot AI requires FFmpeg and FFprobe.\n"
            "Not found:\n" + "\n".join(missing) + "\n\n"
            "Fix: install FFmpeg (Linux: sudo apt install ffmpeg), or set CLIPPILOT_FFMPEG_DIR "
            "(folder containing ffmpeg and ffprobe), or CLIPPILOT_FFMPEG / CLIPPILOT_FFPROBE (full paths), "
            f"in {PROJECT_ROOT / '.env'} or as environment variables."
        )


_validate_executables_on_import()

# ============================================================
# Storage Configuration
# ============================================================
# Base storage directory - next to the project folder by default
CLIPPILOT_STORAGE = _env_path("CLIPPILOT_STORAGE", PROJECT_ROOT.parent / "ClipPilotData")

# Temporary files directory (intermediate audio/video files)
TEMP_DIR = CLIPPILOT_STORAGE / "temp"

# Exports directory (exported MP4 files)
EXPORTS_DIR = CLIPPILOT_STORAGE / "exports"

# Uploads directory (user uploaded videos)
UPLOADS_DIR = CLIPPILOT_STORAGE / "uploads"

# AI model cache (Whisper weights downloaded from Hugging Face)
# Models can live elsewhere (e.g. a separate persistent volume on a server)
MODELS_DIR = _env_path("CLIPPILOT_MODELS_DIR", CLIPPILOT_STORAGE / "models")

# Still images used as preview fallback (videos the browser can't play)
THUMBNAILS_DIR = CLIPPILOT_STORAGE / "thumbnails"
# Background music the user added (their own / licensed files only)
MUSIC_DIR = CLIPPILOT_STORAGE / "music"

# YouTube retrieval (yt-dlp).  Every cache stays on D:; yt-dlp needs a
# JavaScript runtime (Deno) for YouTube, kept next to FFmpeg in tools/.
CACHE_DIR = CLIPPILOT_STORAGE / "cache"
YTDLP_CACHE_DIR = CACHE_DIR / "yt-dlp"
DENO_EXE = _tool("CLIPPILOT_DENO", PROJECT_ROOT.parent / "ClipPilotAI" / "tools" / "deno" / f"deno{EXE}", "deno")
os.environ.setdefault("DENO_DIR", str(CACHE_DIR / "deno"))
YOUTUBE_MAX_HEIGHT = int(os.getenv("CLIPPILOT_YOUTUBE_MAX_HEIGHT", "720"))   # 720p keeps 8 GB RAM happy
YOUTUBE_MAX_DURATION = 3 * 60 * 60                                           # 3 hours

# Low-storage ("audio-first") processing: long YouTube videos are analysed
# from the audio stream only, then just the clip sections are fetched.
TEMP_AUDIO_DIR = TEMP_DIR / "audio"          # transient WAVs for Whisper/speakers
TEMP_SEGMENTS_DIR = TEMP_DIR / "segments"    # clip sections while they download
WORKING_DIR = CLIPPILOT_STORAGE / "working"  # kept sources: video_<id>/audio.* + section files
AUDIO_FIRST_MIN_SECONDS = int(os.getenv("CLIPPILOT_AUDIO_FIRST_MIN_SECONDS", str(10 * 60)))
AUDIO_FIRST_MIN_BYTES = int(os.getenv("CLIPPILOT_AUDIO_FIRST_MIN_MB", "150")) * 1024 * 1024
SEGMENT_PAD = 30.0          # seconds fetched either side of a clip (room to trim)
SEGMENT_MERGE_GAP = 20.0    # sections closer than this are fetched as one
MIN_FREE_BYTES = 1024 ** 3  # always leave 1 GB free on D:

_STORAGE_DIRS = [TEMP_DIR, EXPORTS_DIR, UPLOADS_DIR, MODELS_DIR, THUMBNAILS_DIR, YTDLP_CACHE_DIR,
                 TEMP_AUDIO_DIR, TEMP_SEGMENTS_DIR, WORKING_DIR, MUSIC_DIR]


def ensure_directories():
    """Ensure all required storage directories exist."""
    for dir_path in _STORAGE_DIRS:
        dir_path.mkdir(parents=True, exist_ok=True)
        logger.info(f"Storage directory ensured: {dir_path}")


ensure_directories()

# Keep temp files and model downloads off C:.
# - tempfile.* (used by the transcription service) now writes to TEMP_DIR.
# - Hugging Face / faster-whisper download models into MODELS_DIR.
# setdefault: an explicit user setting always wins.
tempfile.tempdir = str(TEMP_DIR)
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

# Database path - in the backend app directory by default
DATABASE_PATH = _env_path("CLIPPILOT_DB", BACKEND_DIR / "app" / "database.db")

# ============================================================
# Application Settings
# ============================================================

# Whisper model configuration
WHISPER_MODEL_SIZE = os.environ.get("CLIPPILOT_WHISPER_MODEL", "tiny")
WHISPER_COMPUTE_TYPE = "int8"      # CPU int8 inference for 8 GB RAM systems
WHISPER_DEVICE = "cpu"             # Always use CPU
WHISPER_MODELS_DIR = MODELS_DIR / "whisper"

# Video processing limits
MAX_VIDEO_SIZE = 2 * 1024 * 1024 * 1024   # 2GB maximum for 8 GB RAM systems
MAX_CLIP_DURATION = 60         # Maximum clip duration in seconds
MIN_CLIP_DURATION = 15         # Minimum clip duration in seconds
DEFAULT_TARGET_DURATION = 30   # Default target clip duration in seconds

# Supported video formats (via FFmpeg)
SUPPORTED_VIDEO_EXTENSIONS = [
    ".mp4", ".mov", ".mkv", ".webm"
]

# ============================================================
# Exported Paths (for convenience)
# ============================================================

__all__ = [
    "PROJECT_ROOT",
    "FFMPEG_EXE",
    "FFPROBE_EXE",
    "CLIPPILOT_STORAGE",
    "TEMP_DIR",
    "EXPORTS_DIR",
    "UPLOADS_DIR",
    "MODELS_DIR",
    "THUMBNAILS_DIR",
    "DATABASE_PATH",
    "WHISPER_MODEL_SIZE",
    "WHISPER_COMPUTE_TYPE",
    "WHISPER_DEVICE",
    "WHISPER_MODELS_DIR",
    "MAX_VIDEO_SIZE",
    "MAX_CLIP_DURATION",
    "MIN_CLIP_DURATION",
    "DEFAULT_TARGET_DURATION",
    "SUPPORTED_VIDEO_EXTENSIONS",
    "ensure_directories",
]


# ============================================================
# Accounts (public/server mode)
# ============================================================
# off (default): desktop app on 127.0.0.1, no sign-in, everything belongs to
#                the built-in "owner" account; requests from other machines
#                are refused.
# on:            sign-in required for /api (except sign-in itself and health);
#                each user only sees their own projects.
AUTH_ENABLED = os.environ.get("CLIPPILOT_AUTH", "off").strip().lower() in ("on", "1", "true", "yes")
# Browser addresses allowed to call the API from another site (e.g. the
# Cloudflare Pages address). Comma-separated, exact origins.
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("CLIPPILOT_ALLOWED_ORIGINS", "").split(",") if o.strip()]
# Session cookie: "auto" = Secure when the request arrived over HTTPS
COOKIE_SECURE = os.environ.get("CLIPPILOT_COOKIE_SECURE", "auto").strip().lower()
COOKIE_SAMESITE = os.environ.get("CLIPPILOT_COOKIE_SAMESITE", "lax").strip().lower()


# ---------------------------------------------------------------- limits (Phase B)
# Server mode only. Desktop mode keeps the old behaviour: no quotas, one
# job at a time, and jobs interrupted by a restart are marked failed.
def _env_num(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


LIMITS_ENABLED = AUTH_ENABLED and os.environ.get("CLIPPILOT_LIMITS", "on").strip().lower() not in ("off", "0", "false", "no")
MAX_UPLOAD_MB = _env_num("CLIPPILOT_MAX_UPLOAD_MB", 500)                 # per video
MAX_VIDEO_MINUTES = _env_num("CLIPPILOT_MAX_VIDEO_MINUTES", 30)          # per video
STORAGE_QUOTA_GB = _env_num("CLIPPILOT_STORAGE_QUOTA_GB", 5)             # per user
DAILY_PROCESSING_MINUTES = _env_num("CLIPPILOT_DAILY_MINUTES", 120)      # video minutes analysed per user per UTC day
MAX_QUEUED_JOBS = int(_env_num("CLIPPILOT_MAX_QUEUED_JOBS", 30))         # waiting + running, per user
ALLOWED_WHISPER_MODELS = [m.strip() for m in os.environ.get("CLIPPILOT_WHISPER_MODELS", "tiny,base").split(",") if m.strip()]
RATE_LIMIT_PER_MIN = int(_env_num("CLIPPILOT_RATE_LIMIT", 600))          # API requests per user per minute
RATE_LIMIT_WRITES_PER_MIN = int(_env_num("CLIPPILOT_RATE_LIMIT_WRITES", 120))  # POST/PUT/PATCH/DELETE
# Resume queued and interrupted jobs after a restart (default: server mode only)
RESUME_JOBS = os.environ.get("CLIPPILOT_RESUME_JOBS", "on" if AUTH_ENABLED else "off").strip().lower() in ("on", "1", "true", "yes")
# Heavy jobs (analysis, rendering, local AI) at once. 0 = decide from CPU and RAM.
HEAVY_JOBS = int(_env_num("CLIPPILOT_HEAVY_JOBS", 0))
MIN_FREE_RAM_MB = int(_env_num("CLIPPILOT_MIN_FREE_RAM_MB", 1500))       # don't start a 2nd heavy job below this
ZIP_KEEP_HOURS = _env_num("CLIPPILOT_ZIP_KEEP_HOURS", 24)
# Who may import from YouTube links in server mode: admin | everyone | off (see services/url_policy.py)
URL_IMPORT = os.environ.get("CLIPPILOT_URL_IMPORT", "admin").strip().lower()
if URL_IMPORT not in ("admin", "everyone", "off"):
    URL_IMPORT = "admin"


# ---------------------------------------------------------------- YouTube publishing
# Official YouTube Data API v3 + Google OAuth 2.0 (see YOUTUBE_STUDIO.md).
# The client id and secret come from the user's own Google Cloud project;
# without them the Publishing page explains how to set it up.
GOOGLE_CLIENT_ID = os.environ.get("CLIPPILOT_GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("CLIPPILOT_GOOGLE_CLIENT_SECRET", "").strip()
# Address people use to open ClipPilot; the OAuth redirect URI is built from it
# (desktop: http://127.0.0.1:8000, server: https://<ip-with-dashes>.sslip.io)
PUBLIC_URL = (os.environ.get("CLIPPILOT_PUBLIC_URL", "").strip().rstrip("/") or "http://127.0.0.1:8000")
YOUTUBE_REDIRECT_PATH = "/api/youtube/oauth/callback"
# Uploads at the same time (whole server)
YOUTUBE_MAX_UPLOADS = max(1, int(_env_num("CLIPPILOT_YOUTUBE_MAX_UPLOADS", 2 if AUTH_ENABLED else 1)))
# Google's default per-project limits (raise only after Google grants more)
YOUTUBE_DAILY_UPLOADS = int(_env_num("CLIPPILOT_YOUTUBE_DAILY_UPLOADS", 100))
YOUTUBE_DAILY_UNITS = int(_env_num("CLIPPILOT_YOUTUBE_DAILY_UNITS", 10000))
# Encryption key for stored Google tokens (base64, 32 bytes). Generated into
# ClipPilotData/secrets/token.key when not set.
TOKEN_KEY = os.environ.get("CLIPPILOT_TOKEN_KEY", "").strip()
SECRETS_DIR = CLIPPILOT_STORAGE / "secrets"
YOUTUBE_DIR = CLIPPILOT_STORAGE / "youtube"         # copies of thumbnails sent with each publication
