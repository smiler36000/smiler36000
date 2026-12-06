# ClipPilot AI

A local, AI-powered video clipping platform that automatically discovers interesting moments in long-form videos and converts them into short-form clips.

## ▶️ Quick start (current, tested 2026-12-02)

```powershell
& "D:\CLIP PLOTAI\ClipPilot AI\start.ps1"
```

This runs ClipPilot as **one process** at http://127.0.0.1:8000. The backend serves the built app, and the script rebuilds the frontend automatically when its source has changed.

For development (backend plus the Vite dev server with hot reload, at http://localhost:5173):

```powershell
& "D:\CLIP PLOTAI\ClipPilot AI\start.ps1" -Dev
```

To start the backend by hand:

```powershell
cd "D:\CLIP PLOTAI\ClipPilot AI\backend"; .\venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

Tests (run from `backend`). Don't run the unit tests while an analysis or export is in progress.

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

The end-to-end test needs the backend running and a video with speech:

```powershell
.\venv\Scripts\python.exe tests\e2e_api.py "D:\CLIP PLOTAI\ClipPilotData\test_media\talk_h264.mp4"
```

- After an upload, ClipPilot shows a **Ready to analyse** screen. AI analysis only starts when you press **Start AI Analysis**.

- Use `python.exe -m uvicorn`, not `uvicorn.exe`: the venv was created at an older folder path, so its `.exe` launchers are broken.
- Paths are configured in `.env` (see `.env.example`). By default, data lives in `..\ClipPilotData` (uploads, temp, exports, models).
- The first analysis downloads the Whisper `tiny` model (~75 MB) into `ClipPilotData\models`.
- Video encoding uses the best H.264 encoder that works on this PC (`h264_qsv` here). The bundled FFmpeg is an LGPL build without libx264.
- API docs are at http://127.0.0.1:8000/docs. The older sections below describe the original setup and are partly out of date.

## 🔗 Video URL retrieval (paste → clips)

The main screen is URL-first: paste a supported link, choose a clip length, and press **Get clips**. ClipPilot validates the link, retrieves the real video file through the safe downloader, runs FFprobe, starts Whisper + clip detection, and opens the Clip Finder.

Supported providers (modular, in `backend/app/services/retrieval/`):

| Provider | What works | Notes |
|---|---|---|
| Direct HTTPS video | MP4 / MOV / MKV / WebM | Must be a file URL; you confirm you own it or have permission. |
| Google Drive | Public file share links (`/file/d/<id>/view`, `open?id=`, `uc?id=`) | File must be shared with “Anyone with the link”; ClipPilot never signs in. `resourcekey` is preserved. |
| Dropbox | Public file share links (`/s/…`, `/scl/fi/…`) | Uses Dropbox's `dl=1` form and keeps `rlkey`/`st`. |
| Wikimedia Commons | Direct files and `File:` pages | File pages use Commons' official `Special:Redirect/file` endpoint. |
| Internet Archive | Direct files and `/details/<id>` item pages | Item pages are resolved through the official metadata API; a real video file is selected. |
| Pexels / Pixabay / NASA | Direct file links | Marked as free-licence sources; check the individual licence before publishing. |
| YouTube | Public metadata only (title/channel via official oEmbed) | **No video file is retrieved.** YouTube's official APIs do not expose media streams, and ClipPilot does not bypass that. The UI distinguishes “metadata retrieved” from “video retrieved” and points owners to YouTube Studio / Google Takeout. |

No YouTube downloader, `yt-dlp`, cookies, login, DRM or platform restriction bypass is used. TikTok, Instagram, Facebook, X, Twitch, Vimeo and Dailymotion links are refused with an explanation.

Provider code lives in `backend/app/services/retrieval/providers/`; the shared SSRF-safe streaming downloader, size limit (2 GB), redirect re-checking, signature check and FFprobe validation are in `backend/app/services/sources/url_import.py`. Downloads run one at a time on a separate worker; cancellation and failure remove `.part` files. Duplicate active imports are rejected.

Full URL end-to-end test (backend must be running):

```powershell
.\venv\Scripts\python.exe tests\e2e_url_retrieval.py
```

The default source is a public-domain NASA interview on Wikimedia Commons. The test verifies actual retrieval (not metadata), FFprobe, Whisper, clip detection, preview image, export/download, cancellation and temp-file cleanup. It deletes its project unless `--keep` is used.

See `URL_RETRIEVAL_REPORT.md` for the implementation and test report.

## ⚠️ Important: Paid APIs Not Required

ClipPilot AI runs entirely locally. No API keys, no cloud subscriptions, no external AI services required.

## 🖥️ System Requirements

- **RAM:** 8 GB minimum (optimized for this configuration)
- **Storage:** 2+ GB free space for temporary files
- **CPU:** Modern x86_64 or ARM processor with SSE support
- **OS:** Windows 10/11, macOS, or Linux
- **FFmpeg:** Must be installed and available in PATH

## 📦 Installation

### Prerequisites

1. **Install FFmpeg**
   - Download from: https://ffmpeg.org/download.html
   - Or use Chocolatey: `choco install ffmpeg`
   - Or use winget: `winget install ffmpeg`
   - **Critical:** Add FFmpeg to your system PATH during installation

2. **Install Python 3.11+**
   - Download from: https://python.org
   - Select "Add Python to PATH" during installation

3. **Install Node.js 18+**
   - Download from: https://nodejs.org
   - Select "Add to PATH" during installation

### Windows Installation Script

Run the included Windows startup script:

```powershell
.\start-windows.ps1
```

Or manually:

1. Ensure the project directory is on a drive with sufficient space (D: recommended)
2. Run the backend: `cd D:\ClipPilot AI\backend\app && python -m uvicorn main:app --port 8000`
3. Run the frontend: `cd D:\ClipPilot AI\frontend && npx vite --host`
4. Open browser at `http://localhost:5173`

### Manual Setup

#### Backend Installation

```powershell
# Navigate to backend
cd D:\ClipPilot AI\backend

# Create virtual environment
python -m venv venv
.\venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Initialize database
cd app
python -c "from database import init_db; init_db()"

# Start the backend server
uvicorn main:app --host 0.0.0.0 --port 8000
```

#### Frontend Installation

```powershell
# Navigate to frontend
cd D:\ClipPilot AI\frontend

# Install dependencies (may need to clear npm cache first)
npm config set cache "D:\npm-cache" --global
npm install
npm install @vitejs/plugin-react --legacy-peer-deps

# Start development server
npx vite --host
```

## 🚀 Quick Start

1. Start the backend: `cd D:\ClipPilot AI\backend && uvicorn main:app --port 8000`
2. Start the frontend: `cd D:\ClipPilot AI\frontend && npm run dev`
3. Open browser at `http://localhost:5173`
4. Upload a long-form video (MP4, MOV, MKV, or WebM)
5. Click "AI Analysis" to transcribe and detect clips
6. Edit clips and adjust boundaries
7. Export as MP4

## 📁 Project Structure

```
ClipPilot AI/
├── backend/                    # Python FastAPI backend
│   ├── app/                    # Application source
│   │ ├── api/                # REST API endpoints
│   │ ├── services/           # Business logic services
│   │ │   ├── ai/             # AI services
│   │ │   │   ├── transcription/  # Faster-Whisper transcription
│   │ │   │   └── clip_detection/ # Clip scoring & detection
│   │ │   └── video/            # FFmpeg video processing
│   │ ├── models/             # SQLAlchemy models
│   │ ├── database/           # Database setup
│   │ └── utils/              # Utilities (job manager)
│   ├── requirements.txt       # Python dependencies
│   └── main.py               # FastAPI application entry point
├── frontend/                   # React + Vite frontend
│   ├── src/                    # React source
│   │ ├── pages/              # Page components
│   │ │ ├── Dashboard.tsx    # Dashboard page
│   │ │ ├── Upload.tsx       # Upload page
│   │ │ ├── ClipFinder.tsx   # AI Clip Finder
│   │ │ ├── ClipEditor.tsx   # Clip Editor
│   │ │ └── Export.tsx       # Export page
│   │ ├── components/          # Reusable components
│   │ │ ├── common.tsx       # TopBar, SidebarNav
│   │ │ └── layout.tsx       # Page layout
│   ├── vite.config.ts        # Vite config
│   ├── tailwind.config.ts    # Tailwind config
│   ├── postcss.config.ts     # PostCSS config
│   ├── tsconfig.json         # TypeScript config
│   └── package.json           # Frontend dependencies
├── README.md                  # This document
├── install-windows.ps1       # Windows installation script
└── .gitignore               # Git ignore rules
```

## 🛠️ Development Phases

The project is built in 8 phases. Current status:

- **Phase 1:** Project setup and dashboard ✅ - Dashboard, TopBar, SidebarNav, Layout created
- **Phase 2:** Video upload and local storage ⏳ - Upload API endpoints created, frontend Upload page skeleton
- **Phase 3:** FFmpeg integration ⏳ - Video processing service with FFmpeg subprocess execution
- **Phase 4:** Faster-Whisper transcription ⏳ - Transcription service using Faster-Whisper with int8 CPU inference
- **Phase 5:** Automatic clip detection ⏳ - Clip detection service with weighted scoring system
- **Phase 6:** Clip generation and editing ⏳ - Clip editor with boundary editing and export
- **Phase 7:** Subtitles and vertical video ⏳ - Subtitle burning and aspect ratio conversion
- **Phase 8:** Export, testing and optimization ⏳ - Full export pipeline and cleanup

## ✅ Completed Components

### Backend
- FastAPI application with CORS configuration
- SQLite database with SQLAlchemy models (Project, Video, ProcessingJob, Transcript, Clip, Export)
- API routers: health, projects, upload, process, clips, exports
- Transcription service with Faster-Whisper (tiny model, int8 CPU)
- Clip detection service with weighted scoring system
- Video processing service with FFmpeg subprocess execution
- Job manager for sequential processing on 8 GB RAM systems

### Frontend
- React + Vite + TypeScript application
- Tailwind CSS with dark theme and purple/cyan accent colors
- Lucide React icons
- React Router for navigation
- 6 page components: Dashboard, Upload, ClipFinder, ClipEditor, Export, Settings
- Common layout components: TopBar, SidebarNav, Layout

## 🐍 Python Scripts (Backend)

| Command | Description |
|---------|-------------|
| `uvicorn main:app --port 8000` | Start FastAPI development server |
| `python -m pytest` | Run tests (when available) |

## 📦 npm Scripts (Frontend)

| Script | Description |
|--------|-------------|
| `npm run dev` | Start development server (Vite) |
| `npm run build` | Build for production |
| `npm run lint` | Lint TypeScript files |

## 📄 License

This project is for educational and personal use. No paid APIs or cloud subscriptions required.

## 🙋‍♂️ Support

- Issues: GitHub Issues
- Questions: Open an issue on the repository