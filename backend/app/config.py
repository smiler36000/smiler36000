"""Configuration module for ClipPilot AI.

Central configuration for FFmpeg/FFprobe paths, storage locations,
and other application settings. Allows using locally bundled tools
without requiring global Windows installation or PATH modification.

FFmpeg and FFprobe paths are configured for local bundled execution.
Storage locations default to D: drive but can be overridden via
CLIPPILOT_STORAGE environment variable.
"""

import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# ============================================================
# FFmpeg / FFprobe Configuration
# ============================================================
# Local bundled FFmpeg paths - do not require global Windows installation.
# These paths are absolute and point to the included FFmpeg build.

# FFmpeg executable - local bundled build
FFMPEG_EXE = Path(r"D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffmpeg.exe")

# FFprobe executable - local bundled build
FFPROBE_EXE = Path(r"D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffprobe.exe")

# Verify executables exist at startup
def _validate_executables_on_import():
    """Check that FFmpeg and FFprobe executables exist."""
    global FFMPEG_EXE, FFPROBE_EXE
    
    if not FFMPEG_EXE.is_file():
        logger.error(f"FFmpeg not found at: {FFMPEG_EXE}")
    
    if not FFPROBE_EXE.is_file():
        logger.error(f"FFprobe not found at: {FFPROBE_EXE}")
    
    if not FFMPEG_EXE.is_file() or not FFPROBE_EXE.is_file():
        missing = []
        if not FFMPEG_EXE.is_file():
            missing.append(f"FFmpeg: {FFMPEG_EXE}")
        if not FFPROBE_EXE.is_file():
            missing.append(f"FFprobe: {FFPROBE_EXE}")
        
        error_msg = (
            f"ClipPilot AI requires FFmpeg and FFprobe to function.\n"
            f"Missing executables:\n" + "\n".join(missing) + "\n\n"
            f"Expected locations:\n"
            f"  FFmpeg:   {FFMPEG_EXE}\n"
            f"  FFprobe:  {FFPROBE_EXE}\n\n"
            f"Please ensure FFmpeg is installed at the expected location, "
            f"or set the CLIPPILOT_STORAGE environment variable "
            f"to point to your installation directory."
        )
        raise RuntimeError(error_msg)

_validate_executables_on_import()

# ============================================================
# Storage Configuration
# ============================================================
# Base storage directory - defaults to D: drive, overrideable via env var
CLIPPILOT_STORAGE = Path(os.environ.get(
    "CLIPPILOT_STORAGE",
    r"D:\ClipPilotData"
))

# Temporary files directory (processed intermediate files)
TEMP_DIR = CLIPPILOT_STORAGE / "temp"

# Exports directory (exported MP4 files)
EXPORTS_DIR = CLIPPILOT_STORAGE / "exports"

# Uploads directory (user uploaded videos)
UPLOADS_DIR = CLIPPILOT_STORAGE / "uploads"

# Ensure storage directories exist on import
for dir_path in [TEMP_DIR, EXPORTS_DIR, UPLOADS_DIR]:
    dir_path.mkdir(parents=True, exist_ok=True)
    logger.info(f"Storage directory ensured: {dir_path}")


def ensure_directories():
    """Ensure all required storage directories exist.

    Creates TEMP_DIR, EXPORTS_DIR, and UPLOADS_DIR if they don't exist.
    This can be called explicitly if needed, though directories are also
    created on module import.
    """
    for dir_path in [TEMP_DIR, EXPORTS_DIR, UPLOADS_DIR]:
        dir_path.mkdir(parents=True, exist_ok=True)
        logger.info(f"Storage directory ensured: {dir_path}")

# Database path - in application directory
DATABASE_PATH = Path(r"D:\ClipPilot AI\backend\app\database.db")

# ============================================================
# Application Settings
# ============================================================

# Whisper model configuration
WHISPER_MODEL_SIZE = "tiny"        # Initial default model
WHISPER_COMPUTE_TYPE = "int8"      # CPU int8 inference for 8 GB RAM systems
WHISPER_DEVICE = "cpu"             # Always use CPU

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
    "FFMPEG_EXE",
    "FFPROBE_EXE",
    "CLIPPILOT_STORAGE",
    "TEMP_DIR",
    "EXPORTS_DIR",
    "UPLOADS_DIR",
    "DATABASE_PATH",
    "WHISPER_MODEL_SIZE",
    "WHISPER_COMPUTE_TYPE",
    "WHISPER_DEVICE",
    "MAX_VIDEO_SIZE",
    "MAX_CLIP_DURATION",
    "MIN_CLIP_DURATION",
    "DEFAULT_TARGET_DURATION",
    "SUPPORTED_VIDEO_EXTENSIONS",
    "ensure_directories",
]