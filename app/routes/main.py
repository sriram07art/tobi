"""Public landing page and health check endpoint."""

import sqlite3

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    make_response,
    redirect,
    render_template,
    send_from_directory,
    url_for,
)

from app.db import get_db, verify_foreign_keys

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Public landing page for visitors; redirects signed-in students to dashboard."""
    if g.user is not None:
        return redirect(url_for("dashboard.index"))
    return render_template("main/landing.html")


@main_bp.route("/manifest.json")
def manifest():
    """Serve the Web App Manifest from the root URL for Android/Chrome PWA installability."""
    response = make_response(
        send_from_directory(
            current_app.static_folder,
            "manifest.json",
            mimetype="application/manifest+json",
        )
    )
    response.headers["Cache-Control"] = "no-cache" if current_app.config.get("DEBUG") else "public, max-age=3600"
    return response


@main_bp.route("/sw.js")
def service_worker():
    """Serve the root-scoped Service Worker with strict no-cache headers."""
    response = make_response(
        send_from_directory(
            current_app.static_folder,
            "sw.js",
            mimetype="application/javascript",
        )
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


@main_bp.route("/offline")
def offline():
    """Static offline fallback page with zero user-specific data or DB queries."""
    response = make_response(render_template("main/offline.html"))
    response.headers["Cache-Control"] = "no-cache" if current_app.config.get("DEBUG") else "public, max-age=3600"
    return response


@main_bp.route("/health")
def health():
    """Lightweight readiness check used locally and by hosting providers."""
    try:
        db = get_db()
        fk_ok = verify_foreign_keys(db)
        table_count = db.execute(
            "SELECT COUNT(*) AS count FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
        ).fetchone()["count"]
    except sqlite3.Error:
        return jsonify({"status": "degraded", "database": "sqlite"}), 503

    is_ok = bool(fk_ok and table_count >= 7)
    status_code = 200 if is_ok else 503
    return (
        jsonify(
            {
                "status": "ok" if is_ok else "degraded",
                "database": "sqlite",
                "foreign_keys": fk_ok,
                "tables": table_count,
            }
        ),
        status_code,
    )
