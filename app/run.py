"""Start the app with waitress (Gunicorn does not run on Windows): python app/run.py
HOST and PORT default to 127.0.0.1 and 8000. A phone needs an HTTPS tunnel for the camera and location.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # so that "import app" finds the package

from waitress import serve  # noqa: E402

from app import create_app  # noqa: E402

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    try:
        application = create_app()
    except FileNotFoundError as e:                      # the model bundle: weights.pt is not in git
        sys.exit(f"Cannot start: {e}\nThe model weights are not in the repository. See README.md, section Model weights.")
    print(f"Serving on http://{host}:{port}")
    serve(application, host=host, port=port)
