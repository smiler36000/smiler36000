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

## 🔗 YouTube → clips (paste → clips)

ClipPilot is **YouTube-only**. The main screen has one input: paste a single YouTube video link and press **Get clips**. The length presets (Auto, 15–30 s, 30–60 s, 60–90 s) are on the same screen.

Accepted links:

- `https://www.youtube.com/watch?v=…`
- `https://youtu.be/…`
- `https://www.youtube.com/shorts/…`
- `https://www.youtube.com/embed/…`

Every other URL — Google Drive, Dropbox, Vimeo, Instagram, Facebook, X/Twitter, Dailymotion, Internet Archive, Wikimedia Commons, NASA, Pexels, Pixabay, direct video files, and so on — is rejected with a clear message.

### What works, and the honest limitation

YouTube's official APIs (Data API v3 / oEmbed) return **metadata only**: title, channel and thumbnail URL. No official public API returns the video or audio stream. YouTube's terms also do not allow third-party downloading except through YouTube's own features.

ClipPilot therefore:

- validates the link and shows public metadata through the official oEmbed endpoint;
- reports `retrievable: false`, distinguishes `metadata_retrieved` from `content_retrieved`, and never claims the video was fetched;
- **never** treats metadata or a thumbnail as the video file, and uses no downloader, `yt-dlp`, cookies, login, signature extraction or DRM bypass.

The authorised content path is the **owner's own download**:

1. In YouTube Studio (Options → Download) or Google Takeout, download your own upload.
2. Choose that file on the main screen and confirm you have the right to use it.
3. ClipPilot validates it with FFprobe, extracts audio, transcribes it with local Whisper, detects moments, creates titles from the real transcript, and opens the clips in the Clip Finder/editor for preview, editing and export.

If you do not own the video, ask the creator for the original file with permission.

### API

- `POST /api/sources/youtube/validate` — link validation, public metadata and official owner links (no media).
- `POST /api/sources/url/check` — the same honest status; non-YouTube links are rejected.
- `POST /api/sources/url/import` — deliberately refuses automatic retrieval (HTTP 400) with an explanation.
- `POST /api/upload` — owner-file path: local file + validated YouTube `source_url` + `owner_confirmed=true`.

### Retrieval module

`backend/app/services/retrieval/` contains the YouTube-only provider. `backend/app/services/sources/youtube.py` validates links, performs the official oEmbed lookup with bounded retries for transient failures/rate limits, and builds the official Studio/Takeout links. The backend contains no media downloader.

### Tests

```powershell
# Unit tests
cd backend
.\venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"

# YouTube-only end-to-end test (backend must be running)
.\venv\Scripts\python.exe tests\e2e_url_retrieval.py
```

The end-to-end test accepts the four YouTube URL forms, rejects non-YouTube links, verifies metadata-only status, verifies that automatic import is refused, and (when `ClipPilotData/test_media/talk_h264.mp4` exists or `--video` is given) processes an owner-supplied local file through FFprobe → Whisper → clip detection → edit → export. It never claims that YouTube content was retrieved.

See `URL_RETRIEVAL_REPORT.md` for the test report and the remaining limitation.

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