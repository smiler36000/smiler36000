"""Database module for ClipPilot AI using SQLAlchemy and SQLite."""

from typing import Iterator

from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    Float,
    Boolean,
    JSON,
    ForeignKey,
    func,
    create_engine,
    event,
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session

from app.config import DATABASE_PATH, ensure_directories

# Initialize directories on import
ensure_directories()

# SQLite database path - use configured path
SQLALCHEMY_DATABASE_URL = f"sqlite:///{DATABASE_PATH}"

# Create base class BEFORE defining models
Base = declarative_base()

# SQLAlchemy models
class Project(Base):
    """Project model representing a user video project."""
    __tablename__ = "projects"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False, unique=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    status = Column(String(50), default="pending", nullable=False)
    storage_path = Column(String(500), nullable=False)
    video_count = Column(Integer, default=0, nullable=False)
    clip_count = Column(Integer, default=0, nullable=False)
    total_duration = Column(Float, default=0.0, nullable=False)
    # Where the video came from (reference only; ClipPilot never downloads it)
    source_type = Column(String(20), nullable=True)        # e.g. "youtube"
    source_url = Column(String(500), nullable=True)
    source_video_id = Column(String(32), nullable=True)
    source_title = Column(String(300), nullable=True)


class Video(Base):
    """Video model representing an uploaded video."""
    __tablename__ = "videos"
    
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    filename = Column(String(255), nullable=False)
    original_path = Column(String(500), nullable=False)
    storage_path = Column(String(500), nullable=False)
    duration = Column(Float, nullable=False)
    file_size = Column(Integer, nullable=False)
    mime_type = Column(String(100), nullable=True)
    # "full": storage_path is the whole video.  "audio_first": storage_path is
    # the audio stream only; video exists only as VideoSegment sections that
    # are fetched from source_url for the clips.
    media_mode = Column(String(20), nullable=True)
    source_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class VideoSegment(Base):
    """A downloaded section of an audio-first video (absolute source times)."""
    __tablename__ = "video_segments"

    id = Column(Integer, primary_key=True, index=True)
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=False, index=True)
    offset = Column(Float, nullable=False)     # source time of the file's zero (measured)
    start = Column(Float, nullable=False)      # usable range (picture AND sound), source times
    end = Column(Float, nullable=False)
    path = Column(String(500), nullable=False)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    file_size = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ProcessingJob(Base):
    """Processing job model tracking background job status."""
    __tablename__ = "processing_jobs"
    
    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    job_type = Column(String(50), nullable=False)
    status = Column(String(50), default="pending", nullable=False)
    progress = Column(Integer, default=0, nullable=False)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    # Recorded so processing-time estimates can learn from real runs
    whisper_model = Column(String(20), nullable=True)
    transcript_reused = Column(Boolean, nullable=False, default=False, server_default="0")
    # Seconds spent on (optional) speaker detection; excluded from time estimates
    speaker_seconds = Column(Float, nullable=True)
    # Requested clip count / processing mode, and measured stage times
    options = Column(JSON, nullable=True)
    timings = Column(JSON, nullable=True)


class Transcript(Base):
    """Transcript model storing Whisper transcription results."""
    __tablename__ = "transcripts"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=True)
    text = Column(Text, nullable=False)
    language = Column(String(10), default="en", nullable=False)
    duration = Column(Float, nullable=False)
    segments = Column(JSON, nullable=True)
    word_timestamps = Column(JSON, nullable=True)
    # Model that produced this transcript (NULL = made before this was recorded; all were "tiny")
    whisper_model = Column(String(20), nullable=True)
    # Loudness envelope {"hop": 0.25, "db": [...]} for clip detection
    audio_features = Column(JSON, nullable=True)
    # Speaker detection (optional): [{"start", "end", "speaker"}] and run info
    speaker_segments = Column(JSON, nullable=True)
    speaker_info = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Clip(Base):
    """Clip model representing a detected or edited clip."""
    __tablename__ = "clips"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=False)
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=False)
    start_time = Column(Float, nullable=False)
    end_time = Column(Float, nullable=False)
    duration = Column(Float, nullable=False)
    title = Column(String(255), nullable=True)
    score = Column(Float, nullable=True, default=0.0)
    status = Column(String(50), default="pending", nullable=False)
    thumbnail_path = Column(String(500), nullable=True)
    subtitle_path = Column(String(500), nullable=True)
    export_path = Column(String(500), nullable=True)
    # True once the user changed the title or boundaries; re-analysis keeps it
    user_edited = Column(Boolean, nullable=False, default=False, server_default="0")
    # Caption text the user corrected ([{word,start,end}]); NULL = use transcript
    caption_words = Column(JSON, nullable=True)
    # Last caption style options used for this clip
    caption_settings = Column(JSON, nullable=True)
    # Cached face/scene analysis for smart reframing (recomputed if the clip changes)
    reframe_cache = Column(JSON, nullable=True)
    # Why the clip was suggested: score breakdown + plain-language reasons
    score_details = Column(JSON, nullable=True)
    # Suggested titles, description, hashtags (offline or local AI); user edits saved here
    social_metadata = Column(JSON, nullable=True)
    # Manual crop position (0..1 horizontal centre) for the "manual" framing mode
    reframe_x = Column(Float, nullable=True)
    # Creator Studio: analysis + the user's chosen/edited title, description, tags
    studio = Column(JSON, nullable=True)
    # Creator Studio: last thumbnail design (layers, style, background)
    thumbnail_spec = Column(JSON, nullable=True)
    # Per-clip edit plan used for renders (aspect, framing, captions on/off,
    # pause removal, audio, music, fades); set by the AI assistant or editor
    edit_settings = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Export(Base):
    """Export model representing a rendered clip export."""
    __tablename__ = "exports"

    id = Column(Integer, primary_key=True, index=True)
    clip_id = Column(Integer, ForeignKey("clips.id"), nullable=False)
    export_path = Column(String(500), nullable=False)
    status = Column(String(50), default="pending", nullable=False)
    progress = Column(Integer, default=0, nullable=False)
    message = Column(Text, nullable=True)
    # Options it was queued with (kept so a failed export can be retried)
    options = Column(JSON, nullable=True)
    render_seconds = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class YouTubePackage(Base):
    """A "Prepare for YouTube" folder: video, thumbnail, title, description,
    tags, subtitles. Built locally for manual upload; nothing is published."""
    __tablename__ = "youtube_packages"

    id = Column(Integer, primary_key=True, index=True)
    clip_id = Column(Integer, ForeignKey("clips.id"), nullable=False)
    status = Column(String(50), default="pending", nullable=False)
    progress = Column(Integer, default=0, nullable=False)
    message = Column(Text, nullable=True)
    preset = Column(String(20), nullable=False, default="shorts")
    folder = Column(String(500), nullable=True)
    options = Column(JSON, nullable=True)
    files = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class AssistantSession(Base):
    """One AI Editing Assistant conversation, tied to a project (video)."""
    __tablename__ = "assistant_sessions"

    id = Column(Integer, primary_key=True, index=True)
    project_id = Column(Integer, nullable=True)          # None until a video is chosen / imported
    state = Column(JSON, nullable=True)                  # active clip, last targets, pending confirmation, music
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AssistantMessage(Base):
    __tablename__ = "assistant_messages"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("assistant_sessions.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)             # user | assistant
    text = Column(Text, nullable=False)
    actions = Column(JSON, nullable=True)                 # [{action, params, status, summary, refs, clips}]
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ClipRevision(Base):
    """Snapshot of a clip's editable state taken *before* an assistant edit.
    Undo restores the snapshots of one group (one assistant action)."""
    __tablename__ = "clip_revisions"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, nullable=True, index=True)
    group_id = Column(String(40), nullable=False, index=True)
    clip_id = Column(Integer, ForeignKey("clips.id"), nullable=False, index=True)
    label = Column(String(200), nullable=False)
    snapshot = Column(JSON, nullable=False)
    undone = Column(Boolean, nullable=False, default=False, server_default="0")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AssistantTask(Base):
    """Longer assistant work (thumbnails for many clips) run on the job worker."""
    __tablename__ = "assistant_tasks"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, nullable=True, index=True)
    kind = Column(String(40), nullable=False)
    params = Column(JSON, nullable=True)
    status = Column(String(30), default="pending", nullable=False)
    progress = Column(Integer, default=0, nullable=False)
    message = Column(Text, nullable=True)
    result = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class UrlImport(Base):
    """A direct video URL import (Phase 8). Runs on the separate import worker."""
    __tablename__ = "url_imports"

    id = Column(Integer, primary_key=True, index=True)
    url = Column(String(2048), nullable=False)
    host = Column(String(255), nullable=False)
    kind = Column(String(20), nullable=False)            # licensed | own
    site = Column(String(100), nullable=True)            # e.g. "Wikimedia Commons"
    provider = Column(String(30), nullable=True)         # e.g. "google_drive"
    retrieval_method = Column(String(40), nullable=True) # e.g. "public_share_link"
    permission_confirmed = Column(Boolean, default=False, nullable=False)
    status = Column(String(30), default="pending", nullable=False)   # pending/downloading/checking/completed/failed/cancelled
    progress = Column(Integer, default=0, nullable=False)
    bytes_done = Column(Integer, default=0, nullable=False)
    bytes_total = Column(Integer, nullable=True)
    file_name = Column(String(200), nullable=True)
    message = Column(Text, nullable=True)
    project_id = Column(Integer, nullable=True)          # set when finished (no FK: project may be deleted)
    # "Get Clips": start analysis as soon as the video is in (the click is the approval)
    auto_analyze = Column(Boolean, default=False, nullable=False)
    length_preset = Column(String(10), nullable=True)
    retrieval_mode = Column(String(20), nullable=True)   # auto | full | audio_first
    # Extra analysis options when started from the AI assistant (clip count, auto render)
    analysis_options = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 30},
    echo=False,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):
    """Enforce foreign keys and allow the worker thread to write while
    API requests read (WAL journal)."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


# Session factory bound to the engine. Each request (get_db) and each
# background job (SessionLocal()) gets its own short-lived session.
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Initialize database tables."""
    Base.metadata.create_all(bind=engine)
    upgrade_schema()


# Columns added after the first release. SQLite's create_all() never alters
# existing tables, so add any that are missing. Additive only: no column is
# ever dropped or changed, and existing rows keep their data.
_ADDED_COLUMNS = {
    "projects": {
        "source_type": "VARCHAR(20)",
        "source_url": "VARCHAR(500)",
        "source_video_id": "VARCHAR(32)",
        "source_title": "VARCHAR(300)",
    },
    "clips": {
        "user_edited": "BOOLEAN NOT NULL DEFAULT 0",
        "caption_words": "JSON",
        "caption_settings": "JSON",
        "reframe_cache": "JSON",
        "score_details": "JSON",
        "social_metadata": "JSON",
        "reframe_x": "FLOAT",
        "studio": "JSON",
        "thumbnail_spec": "JSON",
        "edit_settings": "JSON",
    },
    "exports": {
        "options": "JSON",
        "render_seconds": "FLOAT",
    },
    "processing_jobs": {
        "whisper_model": "VARCHAR(20)",
        "transcript_reused": "BOOLEAN NOT NULL DEFAULT 0",
        "speaker_seconds": "FLOAT",
        "options": "JSON",
        "timings": "JSON",
    },
    "transcripts": {
        "whisper_model": "VARCHAR(20)",
        "audio_features": "JSON",
        "speaker_segments": "JSON",
        "speaker_info": "JSON",
    },
    "videos": {
        "media_mode": "VARCHAR(20)",
        "source_url": "VARCHAR(500)",
    },
    "url_imports": {
        "auto_analyze": "BOOLEAN NOT NULL DEFAULT 0",
        "length_preset": "VARCHAR(10)",
        "provider": "VARCHAR(30)",
        "retrieval_method": "VARCHAR(40)",
        "retrieval_mode": "VARCHAR(20)",
        "analysis_options": "JSON",
    },
}


def upgrade_schema() -> list:
    """Add missing columns. Backs the database file up once before the
    first change (database.db.bak-YYYYmmdd-HHMMSS, next to the DB on D:).
    Returns the list of columns added."""
    import logging
    import shutil
    import sqlite3
    from datetime import datetime

    missing = []
    with engine.connect() as conn:
        for table, cols in _ADDED_COLUMNS.items():
            existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            missing += [(table, c, ddl) for c, ddl in cols.items() if c not in existing]
    if not missing:
        return []

    if DATABASE_PATH.is_file():
        backup = DATABASE_PATH.with_name(f"{DATABASE_PATH.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
        # Consistent copy even in WAL mode (sqlite3 online backup API)
        src = sqlite3.connect(str(DATABASE_PATH))
        dst = sqlite3.connect(str(backup))
        with dst:
            src.backup(dst)
        src.close()
        dst.close()
        logging.getLogger(__name__).info(f"Database backed up to {backup}")

    with engine.begin() as conn:
        for table, col, ddl in missing:
            conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    logging.getLogger(__name__).info(f"Database schema upgraded: {[f'{t}.{c}' for t, c, _ in missing]}")
    return [f"{t}.{c}" for t, c, _ in missing]