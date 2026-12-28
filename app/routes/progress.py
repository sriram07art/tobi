"""Progress Analytics Blueprint (/progress) — FR-18."""

from flask import Blueprint, g, jsonify, render_template, request

from app.auth_utils import login_required, user_owns_subject
from app.db import get_db
from app.services.analytics import get_progress_data
from app.validators import parse_iso_date, parse_positive_int

progress_bp = Blueprint("progress", __name__, url_prefix="/progress")


def _parse_filters():
    selected_date = parse_iso_date(request.args.get("date"))
    raw_subject = parse_positive_int(request.args.get("subject_id"))
    subject_id = None
    if raw_subject is not None and user_owns_subject(raw_subject, g.user["id"]):
        subject_id = raw_subject
    return selected_date, subject_id


@progress_bp.route("", methods=["GET"])
@login_required
def index():
    """Render the Progress page with weekly KPIs, charts, tables, and subject bars."""
    db = get_db()
    selected_date, subject_id = _parse_filters()
    data = get_progress_data(db, g.user["id"], selected_date=selected_date, subject_id=subject_id)
    return render_template("progress/index.html", active_page="progress", data=data)


@progress_bp.route("/data", methods=["GET"])
@login_required
def data_json():
    """Small JSON endpoint used by Chart.js to draw live progress charts."""
    db = get_db()
    selected_date, subject_id = _parse_filters()
    data = get_progress_data(db, g.user["id"], selected_date=selected_date, subject_id=subject_id)
    return jsonify(
        {
            "week_label": data["week_label"],
            "study_hours": data["study_hours"],
            "completed_items": data["completed_items"],
            "total_items": data["total_items"],
            "completion_rate": data["completion_rate"],
            "daily_hours": data["daily_hours"],
            "weekly_trend": data["weekly_trend"],
            "subject_breakdown": data["subject_breakdown"],
        }
    )
