import sys
sys.path.insert(0, r'D:\ClipPilot AI\backend')

tests = [
    # (import_statement, description)
    ('from ..database import get_db', 'api clips db'),
    ('from ..database import Project, Video', 'api projects db'),
    ('from ..database get_db, Video', 'api upload db'),
    ('from ..services.ai.transcription.service import transcribe_video', 'process py transcript'),
    ('from ..services.video.processor import process_clip', 'process py video'),
    ('from ..utils.job_manager import job_manager', 'process py job'),
    ('from ..services.ai.clip_detection import detect_clips', 'process py clip detect'),
]

for imp, desc in tests:
    try:
        exec(imp)
        print(f'  OK: {desc}')
    except ImportError as e:
        print(f'  FAIL: {desc} - {e}')