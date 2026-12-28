"""Study Planner & Timetable Blueprint (/planner) — FR-13, FR-14, FR-15."""

from datetime import date, timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth_utils import get_owned_record, login_required, user_owns_subject
from app.db import get_db
from app.validators import (
    SESSION_STATUSES,
    format_date_part,
    format_time_part,
    local_now,
    parse_iso_date,
    parse_iso_time,
    parse_positive_int,
)

planner_bp = Blueprint("planner", __name__, url_prefix="/planner")


def _monday_of(target: date) -> date:
    """Return the Monday starting the week containing `target` (SRS 2.6 [A])."""
    return target - timedelta(days=target.weekday())


def _find_overlap(db, user_id: int, start_at: str, end_at: str, exclude_id: int | None = None):
    """Return an overlapping session row for the same user, if one exists."""
    if exclude_id is not None:
        return db.execute(
            """
            SELECT ss.id, ss.topic, ss.start_at, ss.end_at, s.name AS subject_name
            FROM study_sessions ss
            JOIN subjects s ON s.id = ss.subject_id
            WHERE ss.user_id = ? AND ss.id != ?
              AND ss.start_at < ? AND ss.end_at > ?
            ORDER BY ss.start_at ASC LIMIT 1;
            """,
            (user_id, exclude_id, end_at, start_at),
        ).fetchone()
    return db.execute(
        """
        SELECT ss.id, ss.topic, ss.start_at, ss.end_at, s.name AS subject_name
        FROM study_sessions ss
        JOIN subjects s ON s.id = ss.subject_id
        WHERE ss.user_id = ?
          AND ss.start_at < ? AND ss.end_at > ?
        ORDER BY ss.start_at ASC LIMIT 1;
        """,
        (user_id, end_at, start_at),
    ).fetchone()


def _validate_session_form(form, user_id: int) -> tuple[dict, dict[str, str]]:
    subject_id = parse_positive_int(form.get("subject_id"))
    topic = form.get("topic", "").strip()
    session_date = parse_iso_date(form.get("session_date"))
    start_time = parse_iso_time(form.get("start_time"))
    end_time = parse_iso_time(form.get("end_time"))
    status = form.get("status", "Planned").strip() or "Planned"

    errors: dict[str, str] = {}
    if subject_id is None or not user_owns_subject(subject_id, user_id):
        errors["subject_id"] = "Select one of your subjects."

    if len(topic) > 120:
        errors["topic"] = "Topic must be 120 characters or fewer."

    if session_date is None:
        errors["session_date"] = "Choose a valid date."

    if start_time is None or end_time is None:
        errors["time"] = "Enter valid start and end times."
    elif end_time <= start_time:
        errors["time"] = "End time must be after start time."

    if status not in SESSION_STATUSES:
        status = "Planned"

    start_at = (
        f"{session_date.isoformat()}T{start_time.strftime('%H:%M')}"
        if session_date and start_time
        else ""
    )
    end_at = (
        f"{session_date.isoformat()}T{end_time.strftime('%H:%M')}"
        if session_date and end_time
        else ""
    )

    cleaned = {
        "subject_id": subject_id,
        "topic": topic or None,
        "start_at": start_at,
        "end_at": end_at,
        "status": status,
        "session_date": session_date.isoformat() if session_date else local_now().strftime("%Y-%m-%d"),
    }
    return cleaned, errors


def _return_url(form) -> str:
    view = form.get("return_view", "week")
    if view not in ("day", "week"):
        view = "week"
    target = parse_iso_date(form.get("return_date"))
    if target:
        return url_for("planner.index", view=view, date=target.isoformat())
    return url_for("planner.index", view=view)


@planner_bp.route("", methods=["GET"])
@login_required
def index():
    """Show daily or weekly (Mon–Sun) study timetable (FR-14)."""
    db = get_db()
    user_id = g.user["id"]

    view = request.args.get("view", "week")
    if view not in ("day", "week"):
        view = "week"

    today = local_now().date()
    selected_date = parse_iso_date(request.args.get("date")) or today

    if view == "day":
        range_start = selected_date
        range_end = selected_date
        prev_date = selected_date - timedelta(days=1)
        next_date = selected_date + timedelta(days=1)
        heading_sub = selected_date.strftime("%A, %d %B %Y")
    else:
        monday = _monday_of(selected_date)
        range_start = monday
        range_end = monday + timedelta(days=6)
        prev_date = monday - timedelta(days=7)
        next_date = monday + timedelta(days=7)
        heading_sub = (
            f"Week {monday.isocalendar()[1]} · "
            f"{range_start.strftime('%a %d %b')} – {range_end.strftime('%a %d %b')}"
        )

    rows = db.execute(
        """
        SELECT ss.id, ss.subject_id, ss.topic, ss.start_at, ss.end_at, ss.status,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM study_sessions ss
        JOIN subjects s ON s.id = ss.subject_id
        WHERE ss.user_id = ?
          AND ss.start_at >= ?
          AND ss.start_at <= ?
        ORDER BY ss.start_at ASC;
        """,
        (user_id, f"{range_start.isoformat()}T00:00", f"{range_end.isoformat()}T23:59"),
    ).fetchall()

    # Format sessions cleanly for templates and group by ISO date.
    sessions_by_day: dict[str, list[dict]] = {}
    for r in rows:
        item = dict(r)
        day_key = format_date_part(r["start_at"])
        item["date"] = day_key
        item["start_time"] = format_time_part(r["start_at"])
        item["end_time"] = format_time_part(r["end_at"])
        sessions_by_day.setdefault(day_key, []).append(item)

    days = []
    current = range_start
    while current <= range_end:
        iso = current.isoformat()
        days.append(
            {
                "iso": iso,
                "label": current.strftime("%a %d"),
                "full_label": current.strftime("%A, %d %b %Y"),
                "is_today": current == today,
                "sessions": sessions_by_day.get(iso, []),
            }
        )
        current += timedelta(days=1)

    subjects = db.execute(
        "SELECT id, name, code, color FROM subjects WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()

    return render_template(
        "planner/index.html",
        active_page="planner",
        view=view,
        selected_date=selected_date.isoformat(),
        today_iso=today.isoformat(),
        prev_date=prev_date.isoformat(),
        next_date=next_date.isoformat(),
        heading_sub=heading_sub,
        days=days,
        subjects=subjects,
        total_sessions=len(rows),
    )


@planner_bp.route("/sessions", methods=["POST"])
@login_required
def create_session():
    """Create a study session and warn if it overlaps another (FR-13)."""
    cleaned, errors = _validate_session_form(request.form, g.user["id"])
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(_return_url(request.form))

    db = get_db()
    overlap = _find_overlap(db, g.user["id"], cleaned["start_at"], cleaned["end_at"])

    db.execute(
        "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at, status) "
        "VALUES (?, ?, ?, ?, ?, ?);",
        (
            g.user["id"],
            cleaned["subject_id"],
            cleaned["topic"],
            cleaned["start_at"],
            cleaned["end_at"],
            cleaned["status"],
        ),
    )
    db.commit()

    if overlap:
        flash(
            f'Study session saved, but it overlaps with "{overlap["topic"] or overlap["subject_name"]}" '
            f'({format_time_part(overlap["start_at"])}–{format_time_part(overlap["end_at"])}).',
            "warning",
        )
    else:
        flash("Study session scheduled.", "success")
    return redirect(_return_url(request.form))


@planner_bp.route("/sessions/<int:session_id>/edit", methods=["POST"])
@login_required
def edit_session(session_id: int):
    """Edit an existing study session owned by the signed-in student (FR-15)."""
    existing = get_owned_record("study_sessions", session_id)
    cleaned, errors = _validate_session_form(request.form, g.user["id"])
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(_return_url(request.form))

    db = get_db()
    overlap = _find_overlap(
        db, g.user["id"], cleaned["start_at"], cleaned["end_at"], exclude_id=existing["id"]
    )
    db.execute(
        "UPDATE study_sessions SET subject_id = ?, topic = ?, start_at = ?, end_at = ?, status = ? "
        "WHERE id = ? AND user_id = ?;",
        (
            cleaned["subject_id"],
            cleaned["topic"],
            cleaned["start_at"],
            cleaned["end_at"],
            cleaned["status"],
            existing["id"],
            g.user["id"],
        ),
    )
    db.commit()

    if overlap:
        flash(
            f'Study session updated, but it overlaps with "{overlap["topic"] or overlap["subject_name"]}" '
            f'({format_time_part(overlap["start_at"])}–{format_time_part(overlap["end_at"])}).',
            "warning",
        )
    else:
        flash("Study session updated.", "success")
    return redirect(_return_url(request.form))


@planner_bp.route("/sessions/<int:session_id>/toggle", methods=["POST"])
@login_required
def toggle_session(session_id: int):
    """Toggle a session between Planned and Completed (FR-15)."""
    existing = get_owned_record("study_sessions", session_id)
    new_status = "Completed" if existing["status"] != "Completed" else "Planned"
    db = get_db()
    db.execute(
        "UPDATE study_sessions SET status = ? WHERE id = ? AND user_id = ?;",
        (new_status, existing["id"], g.user["id"]),
    )
    db.commit()
    flash(f"Session marked as {new_status.lower()}.", "success")
    next_url = request.form.get("next", "")
    if next_url == "dashboard":
        return redirect(url_for("dashboard.index"))
    return redirect(_return_url(request.form))


@planner_bp.route("/sessions/<int:session_id>/delete", methods=["POST"])
@login_required
def delete_session(session_id: int):
    """Delete a study session owned by the signed-in student (FR-15)."""
    existing = get_owned_record("study_sessions", session_id)
    db = get_db()
    db.execute(
        "DELETE FROM study_sessions WHERE id = ? AND user_id = ?;",
        (existing["id"], g.user["id"]),
    )
    db.commit()
    flash("Study session deleted.", "success")
    return redirect(_return_url(request.form))
