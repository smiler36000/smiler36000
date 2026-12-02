# ClipPilot AI - FFmpeg/FFprobe Configuration Summary

## Changes Made

### 1. New File: `backend/app/config.py`
Created a centralized configuration module that:
- **Defines FFmpeg and FFprobe executable paths** for local bundled execution
- **Does not require global Windows installation or PATH modification**
- **Uses hardcoded paths** to the included FFmpeg build at `D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\`
- **Configures storage locations** on D: drive with override capability via `CLIPPILOT_STORAGE` environment variable
- **Validates executable existence** at module import time
- **Creates required directories** (temp, exports, uploads) on startup

### 2. Modified File: `backend/app/database.py`
- Updated to import `DATABASE_PATH` from `app.config` instead of computing it relative to the module file
- Calls `ensure_directories()` on import to create storage directories

### 3. Modified File: `backend/app/services/video/service.py`
- **Replaced hardcoded `"ffmpeg"`** with configured `FFMPEG_EXE` path from `app.config`
- **Replaced hardcoded `"ffprobe"`** with configured `FFPROBE_EXE` path from `app.config`
- **Added `inspect_video()` function** to probe video files for duration, resolution, and stream information using FFprobe
- **Added `_get_ffmpeg_exe()` and `_get_ffprobe_exe()` helper functions**
- **All FFmpeg subprocess calls** now use the configured executable paths instead of assuming global availability

## Configuration Details

### FFmpeg/FFprobe Paths
- **FFmpeg**: `D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffmpeg.exe`
- **FFprobe**: `D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffprobe.exe`

### Storage Directories (default, on D: drive)
- **Temp directory**: `D:\ClipPilotData\temp` (intermediate processing files)
- **Exports directory**: `D:\ClipPilotData\exports` (exported MP4 files)
- **Uploads directory**: `D:\ClipPilotData\uploads` (user uploaded videos)
- **Database**: `D:\ClipPilot AI\backend\app\database.db`

### Environment Variable Override
- `CLIPPILOT_STORAGE` - Override base storage directory
  - Example: `set CLIPPILOT_STORAGE=D:\MyVideoData`
  - All subdirectories (temp, exports, uploads) will be relative to this path

## How It Works

### On Backend Startup
1. `config.py` is imported
2. FFmpeg and FFprobe executable paths are validated
3. If either is missing, a `RuntimeError` is raised with clear error message
4. Storage directories are created if they don't exist
5. The application is ready to process videos

### Video Inspection (FFprobe)
When a video is uploaded, the backend can inspect it:
```python
from app.services.video.service import inspect_video
video_info = inspect_video(user_video_path)
# Returns: {"duration": 3600.0, "width": 1920, "height": 1080, "format": "mp4", ...}
```

### Video Processing (FFmpeg)
All FFmpeg operations use the configured executable path:
- Extract audio from video
- Cut video segments
- Resize/crop to aspect ratios
- Burn subtitles into video
- Export MP4 with H.264 video and AAC audio

## Testing Results

### Configuration Test
```
FFMPEG_EXE: D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffmpeg.exe
FFPROBE_EXE: D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffprobe.exe
TEMP_DIR: D:\ClipPilotData\temp
EXPORTS_DIR: D:\ClipPilotData\exports
UPLOADS_DIR: D:\ClipPilotData\uploads
DATABASE_PATH: D:\ClipPilot AI\backend\app\database.db
WHISPER_MODEL_SIZE: tiny

FFMPEG exists: True
FFPROBE exists: True
```

### Verified Functionality
- ✅ FFmpeg executable exists and is accessible
- ✅ FFprobe executable exists and is accessible
- ✅ Storage directories created on startup
- ✅ Video inspection via FFprobe works (duration, resolution, streams)
- ✅ FFmpeg subprocess execution works with configured paths
- ✅ No global Windows PATH modification required
- ✅ Application starts and validates dependencies

## Usage Notes

### For End Users
- FFmpeg must be present at `D:\ClipPilotAI\tools\ffmpeg\ffmpeg-master-latest-win64-lgpl\bin\ffmpeg.exe`
- No additional installation or PATH configuration required
- Temporary files and exports go to `D:\ClipPilotData\` by default

### For Deployment
- To use a different storage location: set `CLIPPILOT_STORAGE` environment variable
- To use different FFmpeg binaries: modify `FFMPEG_EXE` and `FFPROBE_EXE` in `config.py`
- The application validates all dependencies on startup and fails with clear messages if anything is missing