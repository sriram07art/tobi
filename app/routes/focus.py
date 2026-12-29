"""Focus Mode Blueprint (/focus) — Pomodoro Timer & Focus History.

Saves completed study and break sessions in SQLite (`focus_sessions`),
scoped strictly to the logged-in student (`g.user["id"]`).
"""

from datetime import datetime, timedelta, timezone

from flask import Blueprint, flash, g, jsonify, redirect, render_template, request, url_for

from app.auth_utils import get_owned_record, login_required, user_owns_subject
from app.db import get_db
from app.validators import get_app_tz, local_now, parse_iso_date, parse_positive_int

focus_bp = Blueprint("focus", __name__, url_prefix="/focus")

# Default durations (minutes) matching StudyFlow's Focus Mode presets.
MODE_DEFAULTS = {
    "focus": 25,
    "short_break": 5,
    "long_break": 15,
}

MODE_LABELS = {
    "focus": "Focus",
    "short_break": "Short break",
    "long_break": "Long break",
}


def format_duration_minutes(minutes: int) -> str:
    """Format total minutes into a readable label (e.g. '25 min', '1h 15m')."""
    total = max(0, int(minutes or 0))
    if total < 60:
        return f"{total} min"
    hours, rem = divmod(total, 60)
    if rem == 0:
        return f"{hours}h"
    return f"{hours}h {rem}m"


def _format_completed_time(utc_iso: str | None) -> str:
    """Convert stored UTC ISO timestamp into APP_TIMEZONE (IST) HH:MM time."""
    if not utc_iso:
        return ""
    try:
        dt_utc = datetime.strptime(utc_iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        return dt_utc.astimezone(get_app_tz()).strftime("%H:%M")
    except ValueError:
        return utc_iso[11:16] if len(utc_iso) >= 16 else ""


def _serialize_session(row) -> dict:
    """Convert a joined `focus_sessions` row into a JSON-safe dict."""
    mode = row["mode"]
    return {
        "id": row["id"],
        "subject_id": row["subject_id"],
        "subject_name": row["subject_name"] or "General study",
        "subject_code": row["subject_code"],
        "subject_color": row["subject_color"] or "#8B5CF6",
        "mode": mode,
        "mode_label": MODE_LABELS.get(mode, mode),
        "duration_minutes": int(row["duration_minutes"]),
        "completed_date": row["completed_date"],
        "completed_at": row["completed_at"],
        "completed_time": _format_completed_time(row["completed_at"]),
        "notes": row["notes"] or "",
        "delete_url": url_for("focus.delete_session", session_id=row["id"]),
    }


def _get_day_stats(db, user_id: int, target_date: str) -> dict:
    """Compute real daily focus totals and session counts for one student."""
    row = db.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN mode = 'focus' THEN duration_minutes ELSE 0 END), 0) AS focus_minutes,
            COALESCE(SUM(CASE WHEN mode = 'focus' THEN 1 ELSE 0 END), 0) AS focus_sessions,
            COALESCE(SUM(CASE WHEN mode != 'focus' THEN 1 ELSE 0 END), 0) AS break_sessions
        FROM focus_sessions
        WHERE user_id = ? AND completed_date = ?;
        """,
        (user_id, target_date),
    ).fetchone()

    focus_minutes = int(row["focus_minutes"] or 0)
    focus_sessions = int(row["focus_sessions"] or 0)
    break_sessions = int(row["break_sessions"] or 0)
    # Daily goal default: 4 focus sessions (100 min) for gentle visual progress.
    goal_minutes = 100
    goal_pct = min(round((focus_minutes / goal_minutes) * 100), 100) if goal_minutes > 0 else 0

    return {
        "date": target_date,
        "focus_minutes": focus_minutes,
        "focus_time_label": format_duration_minutes(focus_minutes),
        "focus_sessions": focus_sessions,
        "break_sessions": break_sessions,
        "total_sessions": focus_sessions + break_sessions,
        "goal_minutes": goal_minutes,
        "goal_pct": goal_pct,
    }


def _get_sessions_for_date(db, user_id: int, target_date: str) -> list[dict]:
    """Fetch completed focus & break sessions for a given date, newest first."""
    rows = db.execute(
        """
        SELECT fs.id, fs.subject_id, fs.mode, fs.duration_minutes,
               fs.completed_date, fs.started_at, fs.completed_at, fs.notes,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM focus_sessions fs
        LEFT JOIN subjects s ON s.id = fs.subject_id
        WHERE fs.user_id = ? AND fs.completed_date = ?
        ORDER BY fs.id DESC;
        """,
        (user_id, target_date),
    ).fetchall()
    return [_serialize_session(r) for r in rows]


def _wants_json() -> bool:
    return (
        request.is_json
        or (
            request.accept_mimetypes.best == "application/json"
            and not request.accept_mimetypes.accept_html
        )
    )


@focus_bp.route("", methods=["GET"])
@login_required
def index():
    """Render the Focus Mode timer studio and daily session history."""
    db = get_db()
    user_id = g.user["id"]
    today = local_now().date()
    selected_date = parse_iso_date(request.args.get("date")) or today
    selected_iso = selected_date.isoformat()
    today_iso = today.isoformat()

    subjects = db.execute(
        "SELECT id, name, code, color FROM subjects WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()

    today_stats = _get_day_stats(db, user_id, today_iso)
    day_stats = today_stats if selected_iso == today_iso else _get_day_stats(db, user_id, selected_iso)
    history = _get_sessions_for_date(db, user_id, selected_iso)

    return render_template(
        "focus/index.html",
        active_page="focus",
        subjects=subjects,
        today_stats=today_stats,
        day_stats=day_stats,
        history=history,
        selected_date=selected_iso,
        today_iso=today_iso,
        is_today=(selected_iso == today_iso),
        date_label=selected_date.strftime("%A, %d %B %Y"),
        prev_date=(selected_date - timedelta(days=1)).isoformat(),
        next_date=(selected_date + timedelta(days=1)).isoformat(),
        mode_defaults=MODE_DEFAULTS,
    )


@focus_bp.route("/data", methods=["GET"])
@login_required
def data_json():
    """Return JSON focus stats and history for a student's selected date."""
    db = get_db()
    user_id = g.user["id"]
    today = local_now().date()
    selected_date = parse_iso_date(request.args.get("date")) or today
    selected_iso = selected_date.isoformat()
    return jsonify(
        {
            "today_stats": _get_day_stats(db, user_id, today.isoformat()),
            "day_stats": _get_day_stats(db, user_id, selected_iso),
            "history": _get_sessions_for_date(db, user_id, selected_iso),
        }
    )


@focus_bp.route("/complete", methods=["POST"])
@login_required
def complete_session():
    """Save a completed focus or break session to SQLite (CSRF-protected)."""
    payload = request.get_json(silent=True) if request.is_json else request.form
    if payload is None:
        payload = {}

    mode = str(payload.get("mode", "focus")).strip()
    if mode not in MODE_DEFAULTS:
        msg = "Invalid focus mode."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("focus.index"))

    raw_duration = payload.get("duration_minutes")
    if raw_duration is None or str(raw_duration).strip() == "":
        duration_minutes = MODE_DEFAULTS[mode]
    else:
        duration_minutes = parse_positive_int(str(raw_duration))
        if duration_minutes is None or duration_minutes < 1 or duration_minutes > 180:
            msg = "Duration must be between 1 and 180 minutes."
            if _wants_json():
                return jsonify({"error": msg}), 400
            flash(msg, "danger")
            return redirect(url_for("focus.index"))

    raw_subject_id = payload.get("subject_id")
    subject_id = None
    if raw_subject_id is not None and str(raw_subject_id).strip() != "":
        parsed_sid = parse_positive_int(str(raw_subject_id))
        if parsed_sid is None or not user_owns_subject(parsed_sid, g.user["id"]):
            msg = "Select one of your subjects or leave it blank."
            if _wants_json():
                return jsonify({"error": msg}), 400
            flash(msg, "danger")
            return redirect(url_for("focus.index"))
        subject_id = parsed_sid

    notes = str(payload.get("notes", "") or "").strip()
    if len(notes) > 200:
        msg = "Notes must be 200 characters or fewer."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(url_for("focus.index"))

    today_iso = local_now().date().isoformat()
    raw_date = payload.get("completed_date")
    if raw_date is not None and str(raw_date).strip() != "":
        parsed_date = parse_iso_date(str(raw_date))
        if parsed_date is None:
            msg = "Invalid completion date."
            if _wants_json():
                return jsonify({"error": msg}), 400
            flash(msg, "danger")
            return redirect(url_for("focus.index"))
        completed_date = parsed_date.isoformat()
    else:
        completed_date = today_iso

    raw_started = payload.get("started_at")
    started_at = str(raw_started).strip()[:30] if raw_started else None

    db = get_db()
    if started_at:
        existing_row = db.execute(
            """
            SELECT fs.id, fs.subject_id, fs.mode, fs.duration_minutes,
                   fs.completed_date, fs.started_at, fs.completed_at, fs.notes,
                   s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
            FROM focus_sessions fs
            LEFT JOIN subjects s ON s.id = fs.subject_id
            WHERE fs.user_id = ? AND fs.mode = ? AND fs.duration_minutes = ?
              AND fs.started_at = ?
            LIMIT 1;
            """,
            (g.user["id"], mode, duration_minutes, started_at),
        ).fetchone()
        if existing_row is not None:
            message = (
                f"{duration_minutes}-minute focus session was already saved."
                if mode == "focus"
                else f"{MODE_LABELS[mode]} ({duration_minutes} min) was already saved."
            )
            if _wants_json():
                return (
                    jsonify(
                        {
                            "id": existing_row["id"],
                            "duplicate": True,
                            "message": message,
                            "session": _serialize_session(existing_row),
                            "today_stats": _get_day_stats(db, g.user["id"], today_iso),
                        }
                    ),
                    200,
                )
            flash(message, "info")
            return redirect(url_for("focus.index", date=existing_row["completed_date"]))

    cursor = db.execute(
        """
        INSERT INTO focus_sessions
            (user_id, subject_id, mode, duration_minutes, completed_date, started_at, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        (
            g.user["id"],
            subject_id,
            mode,
            duration_minutes,
            completed_date,
            started_at,
            notes or None,
        ),
    )
    db.commit()
    new_id = cursor.lastrowid

    saved_row = db.execute(
        """
        SELECT fs.id, fs.subject_id, fs.mode, fs.duration_minutes,
               fs.completed_date, fs.started_at, fs.completed_at, fs.notes,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM focus_sessions fs
        LEFT JOIN subjects s ON s.id = fs.subject_id
        WHERE fs.id = ? AND fs.user_id = ?;
        """,
        (new_id, g.user["id"]),
    ).fetchone()

    message = (
        f"{duration_minutes}-minute focus session completed and saved!"
        if mode == "focus"
        else f"{MODE_LABELS[mode]} ({duration_minutes} min) completed!"
    )

    if _wants_json():
        return (
            jsonify(
                {
                    "id": new_id,
                    "message": message,
                    "session": _serialize_session(saved_row),
                    "today_stats": _get_day_stats(db, g.user["id"], today_iso),
                }
            ),
            201,
        )

    flash(message, "success")
    return redirect(url_for("focus.index", date=completed_date))


@focus_bp.route("/<int:session_id>/delete", methods=["POST"])
@login_required
def delete_session(session_id: int):
    """Delete a completed focus session owned by the signed-in student."""
    existing = get_owned_record("focus_sessions", session_id)
    db = get_db()
    db.execute(
        "DELETE FROM focus_sessions WHERE id = ? AND user_id = ?;",
        (existing["id"], g.user["id"]),
    )
    db.commit()

    if _wants_json():
        today_iso = local_now().date().isoformat()
        return jsonify(
            {
                "deleted": True,
                "today_stats": _get_day_stats(db, g.user["id"], today_iso),
                "day_stats": _get_day_stats(db, g.user["id"], existing["completed_date"]),
            }
        )

    flash("Focus session deleted.", "success")
    return redirect(url_for("focus.index", date=existing["completed_date"]))
