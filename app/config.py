"""Configuration classes for the StudyFlow Flask application.

Keeping settings in dedicated classes makes it easy to switch between
development, automated testing (isolated temp database), and production
(strict secret key handling and HTTPS-only cookies).
"""

import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

# Project root directory (parent of the `app/` package).
BASE_DIR = Path(__file__).resolve().parent.parent

# Load variables from a local `.env` file if one exists.
load_dotenv(BASE_DIR / ".env")


def _as_bool(value: str | None, default: bool = False) -> bool:
    """Convert common environment string values into a boolean."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class BaseConfig:
    """Settings shared across all environments."""

    APP_NAME = "StudyFlow"
    APP_SUBTITLE = "Your Smart Academic Companion"

    # Session and cookie security defaults (NFR-06).
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _as_bool(os.environ.get("SESSION_COOKIE_SECURE"), False)
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Reject overly large form submissions (1 MB is generous for text forms).
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024

    # CSRF protection is enabled globally via Flask-WTF (used in Phase 2+).
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Default SQLite database path inside `instance/`.
    _raw_db_path = os.environ.get("DATABASE_PATH", "instance/studyflow.db")
    DATABASE_PATH = str(
        Path(_raw_db_path)
        if Path(_raw_db_path).is_absolute()
        else BASE_DIR / _raw_db_path
    )

    # Timezone policy:
    # - Audit timestamps (`created_at`, `completed_at`) are stored in UTC ISO 8601 (`...Z`).
    # - Schedule/calendar fields (`start_at`, `end_at`, `due_at`, `exam_at`, `task_date`,
    #   `completed_date`) and UI display use APP_TIMEZONE (default: Asia/Kolkata / IST).
    APP_TIMEZONE = os.environ.get("APP_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
    DEBUG = False
    TESTING = False


class DevelopmentConfig(BaseConfig):
    """Settings for local college/dev work."""

    ENV_NAME = "development"
    DEBUG = True
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-insecure-key-change-in-prod"


class TestingConfig(BaseConfig):
    """Settings for pytest runs using a temporary isolated SQLite file."""

    ENV_NAME = "testing"
    TESTING = True
    DEBUG = False
    WTF_CSRF_ENABLED = True
    SECRET_KEY = "test-only-secret-key"
    SESSION_COOKIE_SECURE = False


class ProductionConfig(BaseConfig):
    """Strict settings for live deployment."""

    ENV_NAME = "production"
    DEBUG = False
    SESSION_COOKIE_SECURE = _as_bool(os.environ.get("SESSION_COOKIE_SECURE"), True)
    SECRET_KEY = os.environ.get("SECRET_KEY", "")

    @classmethod
    def validate(cls) -> None:
        """Fail fast at startup if critical production settings are missing."""
        if not cls.SECRET_KEY or cls.SECRET_KEY == "replace-this-with-a-random-64-char-hex-string":
            raise RuntimeError(
                "SECRET_KEY environment variable must be set to a strong random value "
                "when running in production mode."
            )


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
