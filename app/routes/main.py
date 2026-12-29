"""Public landing page and health check endpoint."""

from flask import Blueprint, g, jsonify, redirect, render_template, url_for

from app.db import get_db, verify_foreign_keys

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Public landing page for visitors; redirects signed-in students to dashboard."""
    if g.user is not None:
        return redirect(url_for("dashboard.index"))
    return render_template("main/landing.html")


@main_bp.route("/health")
def health():
    """Lightweight readiness check used locally and by hosting providers."""
    db = get_db()
    fk_ok = verify_foreign_keys(db)
    table_count = db.execute(
        "SELECT COUNT(*) AS count FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
    ).fetchone()["count"]
    return jsonify(
        {
            "status": "ok" if fk_ok and table_count >= 7 else "degraded",
            "database": "sqlite",
            "foreign_keys": fk_ok,
            "tables": table_count,
        }
    )
