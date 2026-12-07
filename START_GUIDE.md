# ClipPilot AI - Start Guide

## Quick Start (3 Steps)

### Step 1: Install Prerequisites

1. **FFmpeg**
   - Download: https://ffmpeg.org/download.html
   - **Critical:** Select "Add FFmpeg to PATH" during installation
   - Or use winget: `winget install ffmpeg`
   - Or use Chocolatey: `choco install ffmpeg`

2. **Python 3.11+**
   - Download: https://python.org
   - Select "Add Python to PATH" during installation

3. **Node.js 18+**
   - Download: https://nodejs.org
   - Select "Add to PATH" during installation

### Step 2: Set Up the Environment

#### Option A: Use the Windows Startup Script (Recommended)
1. Right-click `D:\ClipPilot AI\install-windows.ps1`
2. Select "Run with PowerShell"
3. Or right-click and "Run as administrator"

#### Option B: Manual Setup

**Backend:**
```powershell
# Open PowerShell
cd D:\ClipPilot AI\backend

# Create and activate virtual environment
python -m venv venv
.\venv\Scripts\activate.ps1

# Install dependencies
pip install -r requirements.txt

# Initialize database
cd app
python -c "from database import init_db; init_db()"

# Start the server
uvicorn main:app --port 8000
```

**Frontend:**
```powershell
# Open a new PowerShell window
cd D:\ClipPilot AI\frontend

# Install dependencies (may need to clear cache first)
npm config set cache "D:\npm-cache" --global
npm install
npm install @vitejs/plugin-react --legacy-peer-deps

# Start development server
npx vite --host
```

### Step 3: Start Using the Application

1. Open browser at `http://localhost:5173` (or `http://127.0.0.1:8000` when the app is built)
2. The Dashboard page will load
3. Paste a **single YouTube video link** (`watch?v=`, `youtu.be`, `/shorts/` or `/embed/`)
4. ClipPilot validates the link and reads public metadata. YouTube does **not** provide the video file to third-party apps, so automatic retrieval is not available.
5. For your own video: download it in **YouTube Studio** (Options → Download) or **Google Takeout**, then choose that file on the main screen and confirm you have the right to use it.
6. Press **Get clips** to run the local pipeline: FFprobe → Whisper → clip detection
7. Review recommended clips with scores in the Clip Finder
8. Edit clip boundaries, captions and titles in the Clip Editor
9. Select aspect ratio (9:16 vertical, 16:9 landscape, 1:1 square)
10. Export as an MP4 file

Other sites (Google Drive, Dropbox, Vimeo, Instagram, Facebook, X/Twitter, Dailymotion, Internet Archive, Wikimedia, Pexels, Pixabay, NASA, direct files) are rejected with a clear message.

## Phase-Based Implementation

The application is built in 8 phases. Here's what each phase delivers:

### Phase 1: Project Setup and Dashboard ✅
- Vite + React + TypeScript setup
- Tailwind CSS dark theme
- Dashboard with project stats
- TopBar and SidebarNav components
- Project creation and listing

### Phase 2: Video Upload and Local Storage ⏳
- Drag-and-drop video upload
- File type validation (MP4, MOV, MKV, WebM)
- File size validation (max 2GB)
- Upload progress display
- Cancel upload functionality
- Videos stored locally on disk

### Phase 3: FFmpeg Integration ⏳
- Extract audio from video
- Cut video segments
- Resize/crop to aspect ratios
- Export MP4 with H.264 + AAC
- Safe FFmpeg subprocess execution (no shell injection)
- Temporary file management

### Phase 4: Faster-Whisper Transcription ⏳
- Speech-to-text using Faster-Whisper
- Tiny model with int8 CPU inference
- Sentence-level and word-level timestamps
- English language support initially
- Transcript storage in database
- Temporary file cleanup

### Phase 5: Automatic Clip Detection ⏳
- Weighted scoring system (0-100)
- Strong opening hooks, questions, excitement, surprise
- Storytelling, reactions, emotional language
- Complete ideas, strong endings, context completeness
- Configurable duration range (15s min, 30-45s target, 60s max)
- Up to 5 recommended clips per video
- Modular scoring for future AI enhancements

### Phase 6: Clip Generation and Editing ⏳
- Video preview player with play/pause
- Editable start/end times
- Clip boundary adjustment
- Aspect ratio selector (9:16, 16:9, 1:1)
- Caption editing interface
- Clip status management (pending, approved, rejected)

### Phase 7: Subtitles and Vertical Video ⏳
- Automatic subtitle generation from Whisper timestamps
- Editable subtitle text
- Font size adjustment
- Subtitle positioning (top, bottom, middle)
- Caption background/opacity
- Highlight important words
- SRT export
- Burn subtitles into MP4
- Intelligent center cropping for vertical video

### Phase 8: Export, Testing and Optimization ⏳
- Full export pipeline (render → download)
- Individual clip downloads
- Export status tracking
- Cleanup of temporary files
- Performance optimization for 8 GB RAM
- Duplicate video detection
- Resource release between jobs

## Disk Space Management

### Temporary Files
- Audio extracts stored temporarily on disk
- Processed video segments stored temporarily
- Exported MP4 files stored in `exports/` directory

### Cleanup
- Temporary audio files removed after transcription
- Exported files can be deleted via the UI
- Completed projects can be deleted
- User can manage storage from Settings page

### Recommended Storage
- Minimum 2 GB free space on D: drive
- Temporary files directory: `D:\ClipPilot AI\uploads\` and `D:\ClipPilot AI\exports\`
- Users can change storage path in Settings

## Development Commands

### Backend Development
```powershell
cd D:\ClipPilot AI\backend
.\venv\Scripts\activate.ps1
uvicorn main:app --port 8000
```

### Frontend Development
```powershell
cd D:\ClipPilot AI\frontend
npm rundev  # or: npx vite --host
```

### Running Tests (when available)
```powershell
# Backend
cd D:\ClipPilot AI\backend
python -m pytest

# Frontend
cd D:\ClipPilot AI\frontend
npm run test
```

## Need Help?

- **FFmpeg issues:** Ensure FFmpeg is installed and in PATH
- **Memory issues:** The app is optimized for 8 GB RAM - close other applications
- **Import errors:** Run `pip install -r requirements.txt` again
- **Port conflicts:** Change the port in uvicorn command (e.g., `--port 8001`)

## File Reference

Key files located in `D:\ClipPilot AI\`:
- `README.md` - Full documentation
- `install-windows.ps1` - Windows automated setup
- `IMPLEMENTATION_STATUS.md` - Detailed phase status
- `backend/` - Python FastAPI backend
- `frontend/` - React + Vite frontend