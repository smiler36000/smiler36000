import os
import re

base = r'D:\ClipPilot AI\frontend\src\pages'

for root, dirs, files in os.walk(base):
    for fname in files:
        if fname.endswith('.tsx'):
            path = os.path.join(root, fname)
            with open(path, 'r', errors='replace') as fh:
                content = fh.read()
            
            original = content
            
            # Find all <Button ...> opening tags and their corresponding </button> closing tags
            # Find all <button ...> opening tags and their corresponding </Button> closing tags
            
            # Fix: <Button ...> ... </button> -> <Button ...> ... </Button>
            # Replace </button> with </Button> only when preceded by <Button ...> 
            # This is complex to do with regex alone, so let's do it line by line
            
            lines = content.split('\n')
            new_lines = []
            for line in lines:
                stripped = line.strip()
                # If line is just </button> (with optional whitespace), change to </Button>
                if stripped == '</button>':
                    new_lines.append(line.replace('</button>', '</Button>'))
                # If line is just </Button> (with optional whitespace), change to </button>  
                elif stripped == '</Button>':
                    new_lines.append(line.replace('</Button>', '</button>'))
                else:
                    new_lines.append(line)
            
            new_content = '\n'.join(new_lines)
            
            if new_content != original:
                with open(path, 'w', errors='replace') as fh:
                    fh.write(new_content)
                print(f'Fixed: {path}')

print("Done!")