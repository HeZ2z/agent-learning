"""Export the FastAPI OpenAPI schema as stable-sorted JSON."""
import json
import os
import sys

_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from app.main import create_app

app = create_app()
schema = app.openapi()

print(json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True))
