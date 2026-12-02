import sys
sys.path.insert(0, r'D:\ClipPilot AI\backend')
from app.config import FFMPEG_EXE, FFPROBE_EXE, CLIPPILOT_STORAGE
from app.database import Base, engine, get_db, init_db
from app.main import app
print('All imports successful')
print(f'FFMPEG exists: {FFMPEG_EXE.is_file()}')
print(f'FFPROBE exists: {FFPROBE_EXE.is_file()}')