"""Main FastAPI application for ClipPilot AI.

Run from the `backend` folder:
    .\\venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8000

If the frontend has been built (frontend/dist), the same process also serves
the app at http://127.0.0.1:8000, so no separate Node/Vite process is needed
(less RAM on an 8 GB laptop). During development, `npm run dev` on port 5173
still works and proxies /api here.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.config import PROJECT_ROOT
from app.database import init_db
from app.api import auth, projects, upload, process, clips, exports, health, media, settings, sources, history, brand, studio, assistant, gallery, youtube
from app.services.pipeline import clean_leftover_files, register_jobs, recover_interrupted_jobs
from app.utils.job_manager import import_manager, job_manager, light_manager, publish_manager
from app.services import quotas

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class _IgnoreWindowsConnectionReset(logging.Filter):
    """On Windows, asyncio logs a full error trace whenever the browser drops a
    connection (e.g. leaving a page while a video is streaming). Nothing fails;
    hide only that exact message so real errors stay visible."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        return not (isinstance(exc, ConnectionResetError) and "_call_connection_lost" in record.getMessage())


logging.getLogger("asyncio").addFilter(_IgnoreWindowsConnectionReset())

# Create database tables and add any columns introduced since the DB was made
init_db()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    register_jobs()
    from app.services.youtube import publisher
    publisher.register_jobs()
    quotas.install()
    # Server mode picks up queued and interrupted work again; desktop mode
    # marks it failed, as before (CLIPPILOT_RESUME_JOBS overrides).
    resumed = []
    for manager in (job_manager, import_manager, light_manager, publish_manager):
        resumed += manager.recover(config.RESUME_JOBS)
    recover_interrupted_jobs(resumed)
    publisher.recover_interrupted(resumed)
    clean_leftover_files()
    from app.services import zips
    zips.expire_on_start()
    for manager in (job_manager, import_manager, light_manager, publish_manager):
        manager.start()
        manager.refresh_messages()
    yield
    for manager in (publish_manager, light_manager, import_manager, job_manager):
        manager.stop()


app = FastAPI(
    title="ClipPilot AI",
    description="A local AI-powered video clipping platform",
    version="0.3.0",
    lifespan=lifespan,
)

# Per-user request rate limit (server mode). Registered first so it runs
# after auth_middleware has worked out who is asking.
app.middleware("http")(quotas.rate_limit_middleware)
# Who is making each /api request (desktop owner, or the signed-in user)
app.middleware("http")(auth.auth_middleware)

# CORS - the Vite dev server, plus any origins set in CLIPPILOT_ALLOWED_ORIGINS
# (e.g. the Cloudflare Pages address in server mode)
app.add_middleware(
    CORSMiddleware,
    # Server mode: only the addresses in CLIPPILOT_ALLOWED_ORIGINS (e.g. the
    # Cloudflare Pages site). Desktop mode: also the Vite dev server.
    allow_origins=([] if config.AUTH_ENABLED else ["http://localhost:5173", "http://127.0.0.1:5173"]) + config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(upload.router, prefix="/api/upload", tags=["upload"])
app.include_router(process.router, prefix="/api/process", tags=["process"])
app.include_router(clips.router, prefix="/api/clips", tags=["clips"])
app.include_router(exports.router, prefix="/api/exports", tags=["exports"])
app.include_router(media.router, prefix="/api/media", tags=["media"])
app.include_router(settings.router, prefix="/api/settings", tags=["settings"])
app.include_router(sources.router, prefix="/api/sources", tags=["sources"])
app.include_router(brand.router, prefix="/api/brand", tags=["brand"])
app.include_router(studio.router, prefix="/api/studio", tags=["studio"])
app.include_router(assistant.router, prefix="/api/assistant", tags=["assistant"])
app.include_router(gallery.router, prefix="/api/gallery", tags=["gallery"])
app.include_router(youtube.router, prefix="/api/youtube", tags=["youtube"])
app.include_router(history.router, prefix="/api", tags=["history"])
app.include_router(health.router, prefix="/api", tags=["health"])


@app.get("/health", include_in_schema=False)
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}


FRONTEND_DIST = (PROJECT_ROOT / "frontend" / "dist").resolve()
_INDEX = FRONTEND_DIST / "index.html"

if _INDEX.is_file():
    if (FRONTEND_DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def frontend(full_path: str):
        """Serve the built React app; unknown paths get index.html so
        client-side routes (/upload, /clip-finder, ...) work on reload."""
        if full_path.startswith("api/") or full_path in ("docs", "redoc", "openapi.json"):
            raise HTTPException(status_code=404, detail="Not Found")
        if full_path:
            candidate = (FRONTEND_DIST / full_path).resolve()
            # Never serve anything outside the dist folder
            if candidate.is_file() and FRONTEND_DIST in candidate.parents:
                return FileResponse(candidate)
        # never cache the page itself: after an update it must point at the
        # new asset files (the old ones are deleted by the build)
        return FileResponse(_INDEX, headers={"Cache-Control": "no-cache"})
else:

    @app.get("/", tags=["root"])
    async def root():
        """Frontend not built: API only (run `npm run build` in frontend/)."""
        return {"message": "ClipPilot AI API", "version": "0.3.0", "docs": "/docs", "frontend": "not built"}
