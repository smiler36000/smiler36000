import os
import sys

base = r'D:\ClipPilot AI\backend'

# All files with from .. imports that need to be fixed
fixes = [
    # (filepath, old_import, new_import)
    (r'D:\ClipPilot AI\backend\app\api\clips.py', 
     'from ..database import get_db, Project, Video, Clip, Export',
     'from app.database import get_db, Project, Video, Clip, Export'),
    (r'D:\ClipPilot AI\backend\app\api\exports.py', 
     'from ..database import get_db, Clip, Export',
     'from app.database import get_db, Clip, Export'),
    (r'D:\ClipPilot AI\backend\app\api\exports.py', 
     'from ..services.video.processor import export_clip as do_export',
     'from app.services.video.processor import export_clip as do_export'),
    (r'D:\ClipPilot AI\backend\app\api\process.py', 
     'from ..database import ProcessingJob, Project, Video, Transcript',
     'from app.database import ProcessingJob, Project, Video, Transcript'),
    (r'D:\ClipPilot AI\backend\app\api\process.py', 
     'from ..services.ai.transcription.service import transcribe_video',
     'from app.services.ai.transcription.service import transcribe_video'),
    (r'D:\ClipPilot AI\backend\app\api\process.py', 
     'from ..services.video.processor import process_clip',
     'from app.services.video.processor import process_clip'),
    (r'D:\ClipPilot AI\backend\app\api\process.py', 
     'from ..utils.job_manager import job_manager',
     'from app.utils.job_manager import job_manager'),
    (r'D:\ClipPilot AI\backend\app\api\process.py', 
     'from ..services.ai.clip_detection import detect_clips',
     'from app.services.ai.clip_detection import detect_clips'),
    (r'D:\ClipPilot AI\backend\app\api\projects.py', 
     'from ..database import get_db, Project, Video',
     'from app.database import get_db, Project, Video'),
    (r'D:\ClipPilot AI\backend\app\api\upload.py', 
     'from ..database import get_db, Video',
     'from app.database import get_db, Video'),
    (r'D:\ClipPilot AI\backend\app\services\ai\clip_detection\service.py', 
     'from ..database import get_db, Clip, Project, Video, Transcript',
     'from app.database import get_db, Clip, Project, Video, Transcript'),
    (r'D:\ClipPilot AI\backend\app\services\video\service.py', 
     'from ..database import get_db, Clip',
     'from app.database import get_db, Clip'),
    (r'D:\ClipPilot AI\backend\app\services\video\service.py', 
     'from ..config import FFMPEG_EXE, FFPROBE_EXE',
     'from app.config import FFMPEG_EXE, FFPROBE_EXE'),
    (r'D:\ClipPilot AI\backend\app\utils\job_manager.py', 
     'from ..database import get_db, ProcessingJob, Project',
     'from app.database import get_db, ProcessingJob, Project'),
]

for filepath, old_import, new_import in fixes:
    with open(filepath, 'r') as f:
        content = f.read()
    if old_import in content:
        content = content.replace(old_import, new_import)
        with open(filepath, 'w') as f:
            f.write(content)
        print(f'  FIXED: {os.path.basename(filepath)}')
    else:
        print(f'  NOT FOUND: {os.path.basename(filepath)}')

print(f'\\nTotal fixed: {sum(1 for _ in fixes)}')