import sys
import os

sys.path.insert(0, r'D:\ClipPilot AI\backend\app')

from config import BASE_DIR, FFMPEG_EXE, FFPROBE_EXE

print(f"BASE_DIR: {BASE_DIR}")
print(f"BASE_DIR type: {type(BASE_DIR)}")
print(f"BASE_DIR resolved: {BASE_DIR.resolve()}")
print(f"\nFFMPEG_EXE: {FFMPEG_EXE}")
print(f"FFMPEG_EXE resolved: {FFMPEG_EXE.resolve()}")
print(f"FFMPEG_EXE absolute: {FFMPEG_EXE.absolute()}")
print(f"\nFFMPEG_EXE str: '{str(FFMPEG_EXE)}'")
print(f"\nOS sep: {os.sep}")
print(f"\nCheck if file exists at str path: {os.path.isfile(str(FFMPEG_EXE))}")
print(f"Check if file exists at resolved: {os.path.isfile(FFMPEG_EXE.resolve())}")
print(f"\nCheck if dir exists: {os.path.isdir(str(FFMPEG_EXE.parent))}")
print(f"\nList tools dir: {os.listdir(str(BASE_DIR / 'tools' / 'ffmpeg' / 'ffmpeg-master-latest-win64-lgpl' / 'bin'))}")