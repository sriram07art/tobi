"""Dashboard Blueprint (/dashboard) — FR-04, FR-19."""

from flask import Blueprint, g, render_template

from app.auth_utils import login_required
from app.db import get_db
from app.services.analytics import get_dashboard_data

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/dashboard")
@login_required
def index():
    """Render the student's live dashboard using real database records."""
    db = get_db()
    data = get_dashboard_data(db, g.user["id"])
    return render_template("dashboard/index.html", active_page="dashboard", data=data)
