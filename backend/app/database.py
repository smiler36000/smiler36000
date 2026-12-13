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
from sqlalchemy import select
from sqlalchemy.orm import declarative_base, sessionmaker, Session, with_loader_criteria
from starlette.requests import Request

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
    # Unique per owner (see _rebuild_projects_table); was unique globally before accounts
    name = Column(String(255), nullable=False)
    owner_id = Column(Integer, nullable=True, index=True)   # users.id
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
    owner_id = Column(Integer, nullable=True, index=True)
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
    owner_id = Column(Integer, nullable=True, index=True)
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
    owner_id = Column(Integer, nullable=True, index=True)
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


# ---------------------------------------------------------------- accounts

class User(Base):
    """A ClipPilot account. In desktop mode (CLIPPILOT_AUTH=off) everything
    belongs to the built-in admin account "owner"."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(32), nullable=False, unique=True)
    password_hash = Column(String(300), nullable=True)   # None: can't sign in (desktop owner before a password is set)
    role = Column(String(10), nullable=False, default="user")   # admin | user
    disabled = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_login_at = Column(DateTime(timezone=True), nullable=True)


class AuthSession(Base):
    """A signed-in browser. Only a SHA-256 of the token is stored."""
    __tablename__ = "auth_sessions"

    id = Column(Integer, primary_key=True, index=True)
    token_hash = Column(String(64), nullable=False, unique=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    user_agent = Column(String(200), nullable=True)


class Invite(Base):
    """Single-use sign-up code made by an admin. Only a SHA-256 is stored."""
    __tablename__ = "invites"

    id = Column(Integer, primary_key=True, index=True)
    code_hash = Column(String(64), nullable=False, unique=True)
    hint = Column(String(8), nullable=False)               # first characters, to recognise it in the list
    note = Column(String(200), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    used_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    used_at = Column(DateTime(timezone=True), nullable=True)
    revoked = Column(Boolean, nullable=False, default=False)


class UserPreference(Base):
    """A user's own defaults (server mode): clip lengths, captions, export
    format, brand kit... Server-wide settings stay in settings.json."""
    __tablename__ = "user_preferences"

    user_id = Column(Integer, ForeignKey("users.id"), primary_key=True)
    data = Column(JSON, nullable=False, default=dict)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True)


# ---------------------------------------------------------------- job queue (Phase B)

class QueuedJob(Base):
    """One piece of background work. Kept in the database so queued work
    survives a restart and can be shared fairly between users. Internal:
    never returned to users as-is (see app.utils.job_manager)."""
    __tablename__ = "job_queue"

    id = Column(Integer, primary_key=True)
    lane = Column(String(20), nullable=False, index=True)      # heavy | import | light
    kind = Column(String(40), nullable=False)                  # process, export, url_import, zip...
    item_id = Column(Integer, nullable=False)
    owner_id = Column(Integer, nullable=True, index=True)
    status = Column(String(20), nullable=False, default="queued", index=True)  # queued/running/done/failed/cancelled
    attempts = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=1)
    run_after = Column(DateTime(timezone=True), nullable=True)  # retry back-off
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)


class ZipJob(Base):
    """A .zip of finished files, built in the background (server mode)."""
    __tablename__ = "zip_jobs"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=True, index=True)
    spec = Column(JSON, nullable=False)                        # what to put in it
    label = Column(String(200), nullable=False, default="clippilot")
    status = Column(String(20), nullable=False, default="pending")   # pending/processing/completed/failed/cancelled
    progress = Column(Integer, nullable=False, default=0)
    message = Column(Text, nullable=True)
    path = Column(String(1024), nullable=True)
    size = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------- YouTube publishing

class YouTubeConnection(Base):
    """A YouTube channel a ClipPilot user connected with Google OAuth.
    Tokens are encrypted (app.services.youtube.crypto) and never leave the
    backend. Kept after disconnecting (tokens wiped) so history still has
    its channel name."""
    __tablename__ = "youtube_connections"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=True, index=True)
    channel_id = Column(String(64), nullable=False)
    channel_title = Column(String(200), nullable=True)
    channel_thumbnail = Column(String(500), nullable=True)
    refresh_token_enc = Column(Text, nullable=True)
    access_token_enc = Column(Text, nullable=True)
    access_expires_at = Column(DateTime(timezone=True), nullable=True)
    scopes = Column(Text, nullable=True)
    status = Column(String(20), nullable=False, default="active")     # active | needs_reconnect | disconnected
    # YouTube set a video we asked to be public/unlisted to private
    privacy_locked = Column(Boolean, nullable=False, default=False)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class YouTubeOAuthState(Base):
    """One "Connect YouTube" attempt. Only a SHA-256 of the state is kept;
    single use, expires after a few minutes, bound to the user who started it."""
    __tablename__ = "youtube_oauth_states"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=True, index=True)
    state_hash = Column(String(64), nullable=False, unique=True)
    return_to = Column(String(300), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)


class YouTubePublication(Base):
    """One clip sent (or being sent) to one YouTube channel. The unique
    idempotency key (owner + channel + clip) means a clip is uploaded to a
    channel at most once; a retry reuses the stored upload session / video id."""
    __tablename__ = "youtube_publications"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, nullable=True, index=True)
    connection_id = Column(Integer, ForeignKey("youtube_connections.id"), nullable=False, index=True)
    channel_id = Column(String(64), nullable=False)
    clip_id = Column(Integer, nullable=True, index=True)        # no FK: history survives deleting the clip
    project_id = Column(Integer, nullable=True)
    export_id = Column(Integer, nullable=True)
    batch_id = Column(String(40), nullable=True, index=True)
    idempotency_key = Column(String(64), nullable=False, unique=True)
    project_name = Column(String(255), nullable=True)            # kept for history
    file_path = Column(String(1024), nullable=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    tags = Column(JSON, nullable=True)
    category_id = Column(String(10), nullable=False, default="22")
    privacy = Column(String(10), nullable=False, default="private")    # public | unlisted | private
    made_for_kids = Column(Boolean, nullable=False, default=False)
    thumbnail_file = Column(String(1024), nullable=True)
    status = Column(String(20), nullable=False, default="pending")     # pending/uploading/completed/failed/cancelled
    progress = Column(Integer, nullable=False, default=0)
    bytes_sent = Column(Integer, nullable=False, default=0)
    bytes_total = Column(Integer, nullable=True)
    upload_session_enc = Column(Text, nullable=True)
    session_started_at = Column(DateTime(timezone=True), nullable=True)
    video_id = Column(String(32), nullable=True)
    privacy_result = Column(String(10), nullable=True)                 # what YouTube actually set
    upload_status = Column(String(30), nullable=True)                  # YouTube's status.uploadStatus
    thumbnail_status = Column(String(20), nullable=False, default="none")   # none/pending/uploaded/failed
    thumbnail_message = Column(Text, nullable=True)
    error_code = Column(String(60), nullable=True)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class YouTubeQuota(Base):
    """YouTube Data API use per Pacific-time day. Quota belongs to the
    Google Cloud project, so this is server-wide (not user data)."""
    __tablename__ = "youtube_quota"

    day = Column(String(10), primary_key=True)                  # YYYY-MM-DD, America/Los_Angeles
    units_used = Column(Integer, nullable=False, default=0)
    uploads_used = Column(Integer, nullable=False, default=0)
    units_exhausted = Column(Boolean, nullable=False, default=False)
    uploads_exhausted = Column(Boolean, nullable=False, default=False)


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


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one database session per request, limited to the
    signed-in user's data (see _owner_filter). Background jobs use
    SessionLocal() directly and see everything."""
    db = SessionLocal()
    user = getattr(request.state, "user", None)
    if user is not None:
        db.info["user_id"] = user.id
    try:
        yield db
    finally:
        db.close()


def user_session(user_id: int) -> Session:
    """A session limited to one user's data (tests, CLI)."""
    db = SessionLocal()
    db.info["user_id"] = user_id
    return db


# ---------------------------------------------------------------- data isolation
#
# Every ORM query made through a user's session (SELECT, UPDATE, DELETE,
# Session.get) only sees rows that user owns: projects by owner_id, and
# everything under a project (videos, transcripts, jobs, clips, exports,
# packages, revisions) through its project. A row someone else owns behaves
# exactly like a row that doesn't exist (404), so ids can't be probed.
# Queries can opt out with .execution_options(all_owners=True) (auth code,
# unique-name checks that must stay internal).

def _owned_projects(uid):
    return select(Project.id).where(Project.owner_id == uid)


def _owned_clips(uid):
    return select(Clip.id).where(Clip.project_id.in_(_owned_projects(uid)))


def _criteria(uid):
    return [
        with_loader_criteria(Project, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(Video, lambda c: c.project_id.in_(_owned_projects(uid)), include_aliases=True),
        with_loader_criteria(VideoSegment, lambda c: c.video_id.in_(
            select(Video.id).where(Video.project_id.in_(_owned_projects(uid)))), include_aliases=True),
        with_loader_criteria(ProcessingJob, lambda c: c.project_id.in_(_owned_projects(uid)), include_aliases=True),
        with_loader_criteria(Transcript, lambda c: c.project_id.in_(_owned_projects(uid)), include_aliases=True),
        with_loader_criteria(Clip, lambda c: c.project_id.in_(_owned_projects(uid)), include_aliases=True),
        with_loader_criteria(Export, lambda c: c.clip_id.in_(_owned_clips(uid)), include_aliases=True),
        with_loader_criteria(YouTubePackage, lambda c: c.clip_id.in_(_owned_clips(uid)), include_aliases=True),
        with_loader_criteria(ClipRevision, lambda c: c.clip_id.in_(_owned_clips(uid)), include_aliases=True),
        with_loader_criteria(AssistantSession, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(AssistantMessage, lambda c: c.session_id.in_(
            select(AssistantSession.id).where(AssistantSession.owner_id == uid)), include_aliases=True),
        with_loader_criteria(AssistantTask, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(UrlImport, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(ZipJob, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(YouTubeConnection, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(YouTubeOAuthState, lambda c: c.owner_id == uid, include_aliases=True),
        with_loader_criteria(YouTubePublication, lambda c: c.owner_id == uid, include_aliases=True),
    ]


@event.listens_for(Session, "do_orm_execute")
def _owner_filter(state):
    uid = state.session.info.get("user_id")
    if uid is None or state.execution_options.get("all_owners"):
        return
    if state.is_select or state.is_update or state.is_delete:
        state.statement = state.statement.options(*_criteria(uid))


_OWNED = ("Project", "AssistantSession", "AssistantTask", "UrlImport", "ZipJob",
          "YouTubeConnection", "YouTubeOAuthState", "YouTubePublication")


@event.listens_for(Session, "before_flush")
def _set_owner(session, _ctx, _instances):
    """New top-level rows belong to the signed-in user. Rows made by a
    background job inherit the owner from what they belong to."""
    uid = session.info.get("user_id")
    for obj in session.new:
        if type(obj).__name__ not in _OWNED or obj.owner_id is not None:
            continue
        if uid is not None:
            obj.owner_id = uid
        elif isinstance(obj, AssistantTask) and obj.session_id:
            owner = session.execute(select(AssistantSession.owner_id).where(AssistantSession.id == obj.session_id)
                                    .execution_options(all_owners=True)).scalar()
            obj.owner_id = owner


def init_db():
    """Initialize database tables."""
    Base.metadata.create_all(bind=engine)
    upgrade_schema()
    _rebuild_projects_table()
    _ensure_owner_indexes()
    assign_unowned_rows()


OWNER_USERNAME = "owner"   # built-in admin; owns everything made in desktop mode


def _backup_database(tag: str) -> None:
    import logging
    import sqlite3
    from datetime import datetime
    if not DATABASE_PATH.is_file():
        return
    backup = DATABASE_PATH.with_name(f"{DATABASE_PATH.name}.bak-{tag}-{datetime.now():%Y%m%d-%H%M%S}")
    src, dst = sqlite3.connect(str(DATABASE_PATH)), sqlite3.connect(str(backup))
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    logging.getLogger(__name__).info(f"Database backed up to {backup}")


def _rebuild_projects_table() -> bool:
    """Project names used to be unique across the whole app; with accounts
    they're unique per owner. SQLite can't drop a UNIQUE constraint, so the
    table is rebuilt (the documented 12-step procedure): same columns, same
    ids, all rows copied, foreign keys checked before committing."""
    import re
    with engine.connect() as conn:
        ddl = conn.exec_driver_sql("select sql from sqlite_master where type='table' and name='projects'").scalar() or ""
    if not re.search(r",\s*UNIQUE \(name\)", ddl):
        return False
    _backup_database("accounts")
    new_ddl = re.sub(r",\s*UNIQUE \(name\)", "", ddl).replace("CREATE TABLE projects", "CREATE TABLE projects_new", 1)
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("BEGIN")
        cur.execute(new_ddl)
        cur.execute("INSERT INTO projects_new SELECT * FROM projects")
        n_old = cur.execute("SELECT count(*) FROM projects").fetchone()[0]
        n_new = cur.execute("SELECT count(*) FROM projects_new").fetchone()[0]
        if n_old != n_new:
            raise RuntimeError(f"projects copy mismatch {n_old} != {n_new}")
        cur.execute("DROP TABLE projects")
        cur.execute("ALTER TABLE projects_new RENAME TO projects")
        cur.execute("CREATE INDEX IF NOT EXISTS ix_projects_id ON projects (id)")
        bad = cur.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            raise RuntimeError(f"foreign key check failed: {bad[:5]}")
        cur.execute("COMMIT")
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.cursor().execute("PRAGMA foreign_keys=ON")
        raw.close()
    import logging
    logging.getLogger(__name__).info("projects table rebuilt: names are now unique per owner")
    return True


def _ensure_owner_indexes() -> None:
    with engine.begin() as conn:
        for table in ("projects", "assistant_sessions", "assistant_tasks", "url_imports"):
            conn.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS ix_{table}_owner_id ON {table} (owner_id)")
        conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ux_projects_owner_name ON projects (owner_id, name)")


def owner_user_id() -> int:
    """Id of the built-in admin account (created on first start)."""
    with SessionLocal() as db:
        u = db.query(User).filter(User.username == OWNER_USERNAME).first()
        if u is None:
            u = User(username=OWNER_USERNAME, role="admin", password_hash=None, disabled=False)
            db.add(u)
            db.commit()
        return u.id


def assign_unowned_rows() -> dict:
    """Rows from before accounts existed (or made by a job without an owner)
    belong to the built-in admin. Nothing is deleted or changed otherwise."""
    oid = owner_user_id()
    done = {}
    with engine.begin() as conn:
        for table in ("projects", "assistant_sessions", "assistant_tasks", "url_imports"):
            done[table] = conn.exec_driver_sql(f"UPDATE {table} SET owner_id = ? WHERE owner_id IS NULL", (oid,)).rowcount
    return done


# Columns added after the first release. SQLite's create_all() never alters
# existing tables, so add any that are missing. Additive only: no column is
# ever dropped or changed, and existing rows keep their data.
_ADDED_COLUMNS = {
    "assistant_sessions": {"owner_id": "INTEGER"},
    "assistant_tasks": {"owner_id": "INTEGER"},
    "projects": {
        "owner_id": "INTEGER",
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
        "owner_id": "INTEGER",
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