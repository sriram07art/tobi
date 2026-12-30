"""Flask application factory for StudyFlow — Student Study Planner.

Using the application factory pattern (`create_app`) lets us:
- Create isolated app instances for automated pytest runs.
- Keep configuration, database wiring, Blueprints, security headers, logging,
  and error handlers modular and easy to understand.
"""

import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, g, render_template
from flask_wtf.csrf import CSRFError, CSRFProtect

from app.config import BASE_DIR, CONFIG_MAP, ProductionConfig
from app.db import init_schema, register_db

# Global CSRF protection extension; initialized inside `create_app`.
csrf = CSRFProtect()

# Redact accidental secrets/passwords/tokens if they ever appear in log messages.
_SENSITIVE_PATTERN = re.compile(
    r"(?i)(password|passwd|csrf_token|secret_key|authorization|cookie)\s*[:=]\s*[^\s,;\"']+"
)


class SensitiveDataFilter(logging.Filter):
    """Mask sensitive key/value pairs before any log record is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = _SENSITIVE_PATTERN.sub(r"\1=[REDACTED]", rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def create_app(config_name: str | None = None, config_override: dict | None = None) -> Flask:
    """Create and configure the Flask application instance."""
    app = Flask(__name__, instance_relative_config=True)

    # Pick environment config (defaults to development locally).
    env = (config_name or os.environ.get("FLASK_ENV") or "development").strip().lower()
    config_cls = CONFIG_MAP.get(env)
    if config_cls is None:
        raise ValueError(f"Unknown FLASK_ENV '{env}'. Use one of: {', '.join(CONFIG_MAP)}")

    app.config.from_object(config_cls)
    if config_override:
        app.config.update(config_override)

    # Enforce strict production settings (e.g. non-empty SECRET_KEY).
    if config_cls is ProductionConfig and not app.config.get("TESTING"):
        ProductionConfig.validate()

    # Configure safe logging (never writes passwords, tokens, or cookies).
    _configure_logging(app)

    # Ensure instance directory exists and register SQLite helpers/CLI.
    os.makedirs(app.instance_path, exist_ok=True)
    register_db(app)

    # Automatically create missing tables on first startup (idempotent).
    if not app.config.get("SKIP_DB_INIT"):
        init_schema(app.config["DATABASE_PATH"])

    # Enable CSRF protection for all state-changing requests (NFR-05).
    csrf.init_app(app)

    # Register modular Blueprints.
    _register_blueprints(app)

    # Attach HTTP security headers to every response.
    _register_security_headers(app)

    # Register custom friendly error pages (NFR-08).
    _register_error_handlers(app)

    return app


def _register_blueprints(app: Flask) -> None:
    """Attach one Blueprint per functional module (SRS Section 5.2)."""
    from app.routes.assignments import assignments_bp
    from app.routes.auth import auth_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.exams import exams_bp
    from app.routes.focus import focus_bp
    from app.routes.main import main_bp
    from app.routes.planner import planner_bp
    from app.routes.profile import profile_bp
    from app.routes.progress import progress_bp
    from app.routes.subjects import subjects_bp
    from app.routes.tasks import tasks_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(subjects_bp)
    app.register_blueprint(planner_bp)
    app.register_blueprint(assignments_bp)
    app.register_blueprint(exams_bp)
    app.register_blueprint(tasks_bp)
    app.register_blueprint(focus_bp)
    app.register_blueprint(progress_bp)
    app.register_blueprint(profile_bp)


def _register_security_headers(app: Flask) -> None:
    """Apply baseline HTTP security headers (OWASP recommendations)."""

    @app.after_request
    def apply_headers(response):
        is_debug = bool(app.config.get("DEBUG"))
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if not is_debug:
            response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        frame_ancestors = "" if is_debug else "frame-ancestors 'none'; "
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            f"{frame_ancestors}"
            "base-uri 'self'; "
            "form-action 'self';",
        )
        if app.config.get("SESSION_COOKIE_SECURE"):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        from flask import request

        # Service worker must never be cached aggressively so updates ship promptly.
        if request.path == "/sw.js":
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        # Cache static assets (CSS/JS/PNG) in production/testing; keep dev fresh for instant UI edits.
        elif response.mimetype in ("text/css", "application/javascript", "text/javascript", "image/png"):
            if app.config.get("DEBUG"):
                response.headers["Cache-Control"] = "no-cache"
            else:
                response.headers["Cache-Control"] = "public, max-age=604800"
        # Prevent browsers from caching private authenticated HTML pages after logout
        # (exclude the static, zero-user-data /offline fallback so the SW can precache it).
        elif (
            getattr(g, "user", None) is not None
            and response.mimetype == "text/html"
            and request.path != "/offline"
        ):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
        return response


def _register_error_handlers(app: Flask) -> None:
    """Render friendly HTML error pages without exposing stack traces (NFR-08)."""

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        from flask import flash, redirect, request, session, url_for

        # If a student double-clicks Logout or submits a stale tab after session
        # expiration / first logout, redirect cleanly to Login instead of showing
        # a raw 400 error page. Logged-in users submitting a bad/missing CSRF
        # token on /logout (or any other route) are STILL strictly rejected.
        if (
            request.endpoint == "auth.logout"
            and request.method == "POST"
            and session.get("user_id") is None
            and getattr(g, "user", None) is None
        ):
            app.logger.info("Stale logout submission ignored (already logged out).")
            flash("You have already been logged out.", "info")
            return redirect(url_for("auth.login"))

        app.logger.warning("CSRF validation rejected a request.")
        return (
            render_template(
                "errors/generic.html",
                status_code=400,
                title="Form session expired",
                message="For your security, please refresh the page and submit the form again.",
            ),
            400,
        )

    @app.errorhandler(400)
    def bad_request(error):
        return (
            render_template(
                "errors/generic.html",
                status_code=400,
                title="Invalid request",
                message="We couldn't understand that request. Please check your input and try again.",
            ),
            400,
        )

    @app.errorhandler(403)
    def forbidden(error):
        return (
            render_template(
                "errors/generic.html",
                status_code=403,
                title="Access denied",
                message="You don't have permission to access this resource.",
            ),
            403,
        )

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def payload_too_large(error):
        return (
            render_template(
                "errors/generic.html",
                status_code=413,
                title="Request too large",
                message="The submitted form data exceeded the allowed size limit.",
            ),
            413,
        )

    @app.errorhandler(500)
    def internal_error(error):
        # Roll back any unfinished DB transaction before rendering error page.
        db = g.get("db")
        if db is not None:
            try:
                db.rollback()
            except Exception:
                pass
        app.logger.error("Internal server error occurred.")
        return render_template("errors/500.html"), 500


def _configure_logging(app: Flask) -> None:
    """Configure console + rotating file logging with sensitive-data redaction."""
    level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    app.logger.setLevel(level)

    formatter = logging.Formatter("[%(asctime)s] %(levelname)s in %(module)s: %(message)s")
    redactor = SensitiveDataFilter()

    if not any(isinstance(f, SensitiveDataFilter) for f in app.logger.filters):
        app.logger.addFilter(redactor)

    if not app.logger.handlers:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        stream_handler.addFilter(redactor)
        app.logger.addHandler(stream_handler)

    if not app.config.get("TESTING"):
        log_dir = Path(BASE_DIR) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "studyflow.log"
        has_file_handler = any(
            isinstance(h, RotatingFileHandler) for h in app.logger.handlers
        )
        if not has_file_handler:
            file_handler = RotatingFileHandler(
                str(log_file), maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            file_handler.setLevel(logging.INFO)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(redactor)
            app.logger.addHandler(file_handler)
