import sys
import os

# Add the backend app to path
sys.path.insert(0, r'D:\ClipPilot AI\backend\app')

# Now import config
from config import BASE_DIR, FFMPEG_EXE, FFPROBE_EXE, STORAGE_BASE, TEMP_DIR, EXPORTS_DIR, UPLOADS_DIR, validate_executables, ensure_directories

print(f"BASE_DIR: {BASE_DIR}")
print(f"FFMPEG_EXE: {FFMPEG_EXE}")
print(f"FFPROBE_EXE: {FFPROBE_EXE}")
print(f"STORAGE_BASE: {STORAGE_BASE}")
print(f"TEMP_DIR: {TEMP_DIR}")
print(f"EXPORTS_DIR: {EXPORTS_DIR}")
print(f"UPLOADS_DIR: {UPLOADS_DIR}")
print(f"\nFFMPEG exists: {FFMPEG_EXE.is_file()}")
print(f"FFPROBE exists: {FFPROBE_EXE.is_file()}")
print(f"STORAGE_BASE exists: {STORAGE_BASE.exists()}")

# Test directory creation
ensure_directories()
print(f"\nAfter ensure_directories:")
print(f"TEMP_DIR exists: {TEMP_DIR.exists()}")
print(f"EXPORTS_DIR exists: {EXPORTS_DIR.exists()}")
print(f"UPLOADS_DIR exists: {UPLOADS_DIR.exists()}")

# Test validation
try:
    validate_executables()
    print("validate_executables: PASS")
except RuntimeError as e:
    print(f"validate_executables: FAIL - {str(e)[:100]}...")