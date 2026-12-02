import sys
sys.path.insert(0, r'D:\ClipPilot AI\backend')

# Test relative import
try:
    from ..database import get_db, Video, Transcript
    print('Relative import SUCCESS')
except ImportError as e:
    print(f'Relative import FAILED: {e}')

# Test absolute import
try:
    from app.database import get_db, Video, Transcript
    print('Absolute import SUCCESS')
except ImportError as e:
    print(f'Absolute import FAILED: {e}')