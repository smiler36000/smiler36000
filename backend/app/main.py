"""Main FastAPI application for ClipPilot AI."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import Base, engine
from app.api import projects, upload, process, clips, exports, health

# Create database tables
Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="ClipPilot AI",
    description="A local AI-powered video clipping platform",
    version="0.1.0",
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
app.include_router(health.router, prefix="/api", tags=["health"])

@app.get("/", tags=["root"])
async def root():
    """Root endpoint."""
    return {"message": "ClipPilot AI API", "version": "0.1.0"}


@app.get("/health", include_in_schema=False)
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy"}