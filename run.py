"""Entry point for running StudyFlow locally (and WSGI target for Gunicorn).

Local development:
    python3 run.py

Production (Gunicorn):
    gunicorn -w 2 -b 0.0.0.0:$PORT "run:app"
"""

import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(host=host, port=port, debug=app.config.get("DEBUG", False))
