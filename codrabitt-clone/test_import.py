import sys
sys.path.insert(0, r'.')
from app.main import app
print('App imported successfully')
print('Routes:')
for r in app.routes:
    if hasattr(r, 'methods'):
        print(f'  {list(r.methods)} {getattr(r, "path", "unknown")}')