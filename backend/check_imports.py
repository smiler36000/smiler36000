import os
import sys

base = r'D:\ClipPilot AI\backend'
sys.path.insert(0, base)

# Check all Python files for import issues
errors = []
for root, dirs, files in os.walk(base):
    for f in files:
        if f.endswith('.py'):
            path = os.path.join(root, f)
            with open(path) as fh:
                for i, line in enumerate(fh, 1):
                    line = line.strip()
                    if line.startswith('from ') and ('...' in line.split(' ', 2)[-1] if len(line.split(' ', 2)) > 2 else False):
                        # Check if it's a relative import
                        if line.startswith('from .') or line.startswith('from ..'):
                            errors.append((path, i, line))

for err in errors:
    print(f'{err[0]}:{err[1]}: {err[2]}')
print(f'Total relative import lines: {len(errors)}')
"