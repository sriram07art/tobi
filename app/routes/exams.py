"""Exams Blueprint (/exams) — FR-12."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth_utils import get_owned_record, login_required, user_owns_subject
from app.db import get_db
from app.validators import (
    format_date_part,
    format_human_datetime,
    format_time_part,
    local_now,
    parse_iso_date,
    parse_iso_time,
    parse_local_datetime,
    parse_positive_int,
)

exams_bp = Blueprint("exams", __name__, url_prefix="/exams")


def _validate_exam_form(form, user_id: int) -> tuple[dict, dict[str, str]]:
    subject_id = parse_positive_int(form.get("subject_id"))
    title = form.get("title", "").strip()
    exam_date = parse_iso_date(form.get("exam_date"))
    exam_time = parse_iso_time(form.get("exam_time", "").strip() or "09:30")
    venue = form.get("venue", "").strip()
    syllabus_notes = form.get("syllabus_notes", "").strip()

    errors: dict[str, str] = {}
    if subject_id is None or not user_owns_subject(subject_id, user_id):
        errors["subject_id"] = "Select one of your subjects."
    if not title:
        errors["title"] = "Exam title is required."
    elif len(title) > 120:
        errors["title"] = "Exam title must be 120 characters or fewer."
    if exam_date is None:
        errors["exam_date"] = "Choose a valid exam date."
    if exam_time is None:
        errors["exam_time"] = "Enter a valid exam time."
    if len(venue) > 100:
        errors["venue"] = "Venue must be 100 characters or fewer."
    if len(syllabus_notes) > 1000:
        errors["syllabus_notes"] = "Syllabus notes must be 1000 characters or fewer."

    exam_at = (
        f"{exam_date.isoformat()}T{exam_time.strftime('%H:%M')}"
        if exam_date and exam_time
        else ""
    )
    cleaned = {
        "subject_id": subject_id,
        "title": title,
        "exam_at": exam_at,
        "venue": venue or None,
        "syllabus_notes": syllabus_notes or None,
    }
    return cleaned, errors


@exams_bp.route("", methods=["GET"])
@login_required
def index():
    """List upcoming or past exams ordered chronologically with countdown."""
    db = get_db()
    user_id = g.user["id"]
    scope = request.args.get("scope", "upcoming")
    if scope not in ("upcoming", "past"):
        scope = "upcoming"

    now = local_now()
    now_iso = now.strftime("%Y-%m-%dT%H:%M")

    if scope == "upcoming":
        rows = db.execute(
            """
            SELECT e.id, e.subject_id, e.title, e.exam_at, e.venue, e.syllabus_notes,
                   s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
            FROM exams e
            JOIN subjects s ON s.id = e.subject_id
            WHERE e.user_id = ? AND e.exam_at >= ?
            ORDER BY e.exam_at ASC;
            """,
            (user_id, now_iso),
        ).fetchall()
    else:
        rows = db.execute(
            """
            SELECT e.id, e.subject_id, e.title, e.exam_at, e.venue, e.syllabus_notes,
                   s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
            FROM exams e
            JOIN subjects s ON s.id = e.subject_id
            WHERE e.user_id = ? AND e.exam_at < ?
            ORDER BY e.exam_at DESC;
            """,
            (user_id, now_iso),
        ).fetchall()

    exams = []
    for r in rows:
        item = dict(r)
        dt = parse_local_datetime(r["exam_at"])
        if dt is None:
            days_left = None
            countdown = "Date TBD"
        else:
            days_left = (dt.date() - now.date()).days
            if days_left < 0:
                countdown = "Past"
            elif days_left == 0:
                countdown = "Today"
            elif days_left == 1:
                countdown = "1 day left"
            else:
                countdown = f"{days_left} days left"

        item["days_left"] = days_left
        item["countdown"] = countdown
        item["exam_display"] = format_human_datetime(r["exam_at"])
        item["exam_date"] = format_date_part(r["exam_at"])
        item["exam_time"] = format_time_part(r["exam_at"])
        exams.append(item)

    upcoming_count = db.execute(
        "SELECT COUNT(*) FROM exams WHERE user_id = ? AND exam_at >= ?;",
        (user_id, now_iso),
    ).fetchone()[0]

    subjects = db.execute(
        "SELECT id, name, code, color FROM subjects WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()

    featured_notes = next((e for e in exams if e["syllabus_notes"]), None)

    return render_template(
        "exams/index.html",
        active_page="exams",
        exams=exams,
        subjects=subjects,
        scope=scope,
        upcoming_count=upcoming_count,
        next_countdown=exams[0]["countdown"] if scope == "upcoming" and exams else None,
        featured_notes=featured_notes,
        default_exam_date=now.strftime("%Y-%m-%d"),
    )


def _exams_return_url(form) -> str:
    """Return a safe /exams URL preserving only validated `upcoming` or `past` scope."""
    scope = (form.get("return_scope") or "").strip().lower()
    if scope in ("upcoming", "past"):
        return url_for("exams.index", scope=scope)
    return url_for("exams.index")


@exams_bp.route("", methods=["POST"])
@login_required
def create():
    """Add a new examination record (FR-12)."""
    cleaned, errors = _validate_exam_form(request.form, g.user["id"])
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(_exams_return_url(request.form))

    db = get_db()
    db.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at, venue, syllabus_notes) "
        "VALUES (?, ?, ?, ?, ?, ?);",
        (
            g.user["id"],
            cleaned["subject_id"],
            cleaned["title"],
            cleaned["exam_at"],
            cleaned["venue"],
            cleaned["syllabus_notes"],
        ),
    )
    db.commit()
    flash(f'Exam "{cleaned["title"]}" added.', "success")
    return redirect(_exams_return_url(request.form))


@exams_bp.route("/<int:exam_id>/edit", methods=["POST"])
@login_required
def edit(exam_id: int):
    """Edit an existing exam owned by the signed-in student (FR-12)."""
    existing = get_owned_record("exams", exam_id)
    cleaned, errors = _validate_exam_form(request.form, g.user["id"])
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(_exams_return_url(request.form))

    db = get_db()
    db.execute(
        "UPDATE exams SET subject_id = ?, title = ?, exam_at = ?, venue = ?, syllabus_notes = ? "
        "WHERE id = ? AND user_id = ?;",
        (
            cleaned["subject_id"],
            cleaned["title"],
            cleaned["exam_at"],
            cleaned["venue"],
            cleaned["syllabus_notes"],
            existing["id"],
            g.user["id"],
        ),
    )
    db.commit()
    flash(f'Exam "{cleaned["title"]}" updated.', "success")
    return redirect(_exams_return_url(request.form))


@exams_bp.route("/<int:exam_id>/delete", methods=["POST"])
@login_required
def delete(exam_id: int):
    """Delete an exam owned by the signed-in student (FR-12)."""
    existing = get_owned_record("exams", exam_id)
    db = get_db()
    db.execute(
        "DELETE FROM exams WHERE id = ? AND user_id = ?;",
        (existing["id"], g.user["id"]),
    )
    db.commit()
    flash(f'Exam "{existing["title"]}" deleted.', "success")
    return redirect(_exams_return_url(request.form))
