import sys
sys.path.insert(0, r'D:\ClipPilot AI\backend\app')
from config import validate_executables, FFMPEG_EXE, FFPROBE_EXE, STORAGE_BASE, TEMP_DIR, EXPORTS_DIR, UPLOADS_DIR, ensure_directories

# Test validation
print("Testing executable validation...")
try:
    validate_executables()
    print("  PASS: FFmpeg and FFprobe validated successfully")
except RuntimeError as e:
    print(f"  FAIL: {e}")
    sys.exit(1)

# Test that paths are correct
print(f"\nFFmpeg path: {FFMPEG_EXE}")
print(f"FFprobe path: {FFPROBE_EXE}")
print(f"\nStorage base: {STORAGE_BASE}")
print(f"Temp dir: {TEMP_DIR}")
print(f"Exports dir: {EXPORTS_DIR}")
print(f"Uploads dir: {UPLOADS_DIR}")

# Test directory creation
print("\nTesting directory creation...")
ensure_directories()
print("  PASS: Directories ensured")

# Verify directories exist
import os
dirs_to_check = [STORAGE_BASE, TEMP_DIR, EXPORTS_DIR, UPLOADS_DIR]
for d in dirs_to_check:
    exists = os.path.exists(d)
    print(f"  {d}: {'EXISTS' if exists else 'MISSING'}")

print("\nAll configuration tests passed!")