"""Main FastAPI application for ClipPilot AI.

Run from the `backend` folder:
    .\\venv\\Scripts\\python.exe -m uvicorn app.main:app --port 8000
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import init_db
from app.api import projects, upload, process, clips, exports, health, media, settings, sources
from app.services.pipeline import clean_leftover_files, register_jobs, recover_interrupted_jobs
from app.utils.job_manager import job_manager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

# Create database tables and add any columns introduced since the DB was made
init_db()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    recover_interrupted_jobs()
    clean_leftover_files()
    register_jobs()
    job_manager.start()
    yield
    job_manager.stop()


app = FastAPI(
    title="ClipPilot AI",
    description="A local AI-powered video clipping platform",
    version="0.2.0",
    lifespan=lifespan,
)

# CORS - restrict to local frontend origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(upload.router, prefix="/api/upload", tags=["upload"])
app.include_router(process.router, prefix="/api/process", tags=["process"])
app.include_router(clips.router, prefix="/api/clips", tags=["clips"])
app.include_router(exports.router, prefix="/api/exports", tags=["exports"])
app.include_router(media.router, prefix="/api/media", tags=["media"])
app.include_router(settings.router, prefix="/api/settings", tags=["settings"])
app.include_router(sources.router, prefix="/api/sources", tags=["sources"])
app.include_router(health.router, prefix="/api", tags=["health"])


@app.get("/", tags=["root"])
async def root():
    """Root endpoint."""
    return {"message": "ClipPilot AI API", "version": "0.2.0", "docs": "/docs"}


@app.get("/health", include_in_schema=False)
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}
