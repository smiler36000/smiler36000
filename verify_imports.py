import sys
sys.path.insert(0, r'D:\ClipPilot AI\backend')

print('=== Import Test ===')
print()

# Test 1: Config
from app.config import FFMPEG_EXE, FFPROBE_EXE, CLIPPILOT_STORAGE
print('OK: app.config imported successfully')

# Test 2: Database
from app.database import Base, engine, get_db, init_db, Project, Video, ProcessingJob, Transcript
print('OK: app.database imported successfully')

# Test 3: Main
from app.main import app
print('OK: app.main imported successfully')

# Test 4: API routers
from app.api.projects import router as projects_router
from app.api.upload import router as upload_router
from app.api.clips import router as clips_router
from app.api.exports import router as exports_router
from app.api.health import router as health_router
from app.api.process import router as process_router
print('OK: All API routers imported successfully')

# Test 5: Services
from app.services.ai.transcription.service import TranscriptionService
from app.services.ai.clip_detection.service import ClipDetectionService
from app.services.video.service import VideoProcessor
print('OK: All services imported successfully')

# Test 6: Utils
from app.utils.job_manager import JobManager
print('OK: Utils imported successfully')

print()
print('=== All imports successful! ===')
print(f'FFMPEG exists: {FFMPEG_EXE.is_file()}')
print(f'Project model: {Project.__tablename__}')
print(f'Video model: {Video.__tablename__}')
print(f' API routes: {len(app.routes)}')