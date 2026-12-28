"""Gunicorn configuration for StudyFlow production deployment.

SQLite supports one writer at a time, so keeping worker count modest (1–2)
with WAL mode and `busy_timeout = 5000` delivers reliable concurrency for a
college web application without lock contention.
"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "2"))
timeout = 60
graceful_timeout = 30
keepalive = 5

# Stream logs to stdout/stderr so hosting platforms capture them cleanly.
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
