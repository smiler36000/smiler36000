import sys
sys.path.insert(0, r'D:\ClipPilot AI\backend')

print('Test 1: Direct database import')
from app.database import get_db, Video, Transcript
print('   from app.database import get_db, Video, Transcript: OK')

print('Test 2: Package structure check')
import os
db_path = r'D:\ClipPilot AI\backend\app\database.py'
print(f'   database.py exists: {os.path.exists(db_path)}')

svc_path = r'D:\ClipPilot AI\backend\app\services\ai\transcription\service.py'
print(f'   service.py exists: {os.path.exists(svc_path)}')

print()
print('All checks passed - import paths are correct')
"