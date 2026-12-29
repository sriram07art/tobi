"""Subjects Blueprint (/subjects) — FR-05, FR-06, FR-07.

Every query is scoped to `g.user["id"]` so students can only see, edit,
and delete their own courses.
"""

import sqlite3

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth_utils import get_owned_record, login_required
from app.db import get_db
from app.validators import HEX_COLOR_RE, SUBJECT_COLORS, escape_like, parse_weekly_target

subjects_bp = Blueprint("subjects", __name__, url_prefix="/subjects")


def _validate_subject_form(form) -> tuple[dict, dict[str, str]]:
    """Validate create/edit subject form inputs on the server."""
    name = form.get("name", "").strip()
    code = form.get("code", "").strip()
    color = form.get("color", "").strip() or SUBJECT_COLORS[0][0]
    target_raw = form.get("weekly_target_hours", "")

    errors: dict[str, str] = {}
    if not name:
        errors["name"] = "Subject name is required."
    elif len(name) > 60:
        errors["name"] = "Subject name must be 60 characters or fewer."

    if len(code) > 15:
        errors["code"] = "Subject code must be 15 characters or fewer."

    if not HEX_COLOR_RE.match(color):
        errors["color"] = "Choose a valid hex color (e.g. #4338CA)."

    weekly_target, target_err = parse_weekly_target(target_raw)
    if target_err:
        errors["weekly_target_hours"] = target_err

    cleaned = {
        "name": name,
        "code": code or None,
        "color": color.upper(),
        "weekly_target_hours": weekly_target if weekly_target is not None else 0.0,
    }
    return cleaned, errors


@subjects_bp.route("", methods=["GET"])
@login_required
def index():
    """List the logged-in student's subjects with real linked record counts."""
    db = get_db()
    user_id = g.user["id"]
    search = request.args.get("q", "").strip()
    sort = request.args.get("sort", "name")

    order_map = {
        "name": "s.name COLLATE NOCASE ASC",
        "target": "s.weekly_target_hours DESC, s.name COLLATE NOCASE ASC",
        "recent": "s.created_at DESC",
    }
    order_sql = order_map.get(sort, order_map["name"])

    params: list = [user_id, user_id, user_id, user_id, user_id]
    where_sql = "WHERE s.user_id = ?"
    if search:
        where_sql += " AND (s.name LIKE ? ESCAPE '\\' OR COALESCE(s.code, '') LIKE ? ESCAPE '\\')"
        like = f"%{escape_like(search)}%"
        params.extend([like, like])

    subjects = db.execute(
        f"""
        SELECT
            s.id, s.name, s.code, s.color, s.weekly_target_hours, s.created_at,
            COALESCE(ss.cnt, 0) AS session_count,
            COALESCE(a.cnt, 0)  AS assignment_count,
            COALESCE(e.cnt, 0)  AS exam_count,
            COALESCE(t.cnt, 0)  AS task_count
        FROM subjects s
        LEFT JOIN (
            SELECT subject_id, COUNT(*) AS cnt FROM study_sessions WHERE user_id = ? GROUP BY subject_id
        ) ss ON ss.subject_id = s.id
        LEFT JOIN (
            SELECT subject_id, COUNT(*) AS cnt FROM assignments WHERE user_id = ? GROUP BY subject_id
        ) a ON a.subject_id = s.id
        LEFT JOIN (
            SELECT subject_id, COUNT(*) AS cnt FROM exams WHERE user_id = ? GROUP BY subject_id
        ) e ON e.subject_id = s.id
        LEFT JOIN (
            SELECT subject_id, COUNT(*) AS cnt FROM tasks WHERE user_id = ? GROUP BY subject_id
        ) t ON t.subject_id = s.id
        {where_sql}
        ORDER BY {order_sql};
        """,
        params,
    ).fetchall()

    total_target = round(sum(row["weekly_target_hours"] for row in subjects), 1)
    # Suggest next palette color not yet heavily used.
    default_color = SUBJECT_COLORS[len(subjects) % len(SUBJECT_COLORS)][0]

    return render_template(
        "subjects/index.html",
        active_page="subjects",
        subjects=subjects,
        total_target=total_target,
        subject_colors=SUBJECT_COLORS,
        default_color=default_color,
        search=search,
        sort=sort if sort in order_map else "name",
    )


@subjects_bp.route("", methods=["POST"])
@login_required
def create():
    """Create a new subject for the signed-in student (FR-05)."""
    cleaned, errors = _validate_subject_form(request.form)
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(url_for("subjects.index"))

    db = get_db()
    try:
        db.execute(
            "INSERT INTO subjects (user_id, name, code, color, weekly_target_hours) "
            "VALUES (?, ?, ?, ?, ?);",
            (
                g.user["id"],
                cleaned["name"],
                cleaned["code"],
                cleaned["color"],
                cleaned["weekly_target_hours"],
            ),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        flash(f'A subject named "{cleaned["name"]}" already exists.', "danger")
        return redirect(url_for("subjects.index"))

    flash(f'Subject "{cleaned["name"]}" added.', "success")
    return redirect(url_for("subjects.index"))


@subjects_bp.route("/<int:subject_id>/edit", methods=["POST"])
@login_required
def edit(subject_id: int):
    """Update an existing subject owned by the signed-in student (FR-06)."""
    subject = get_owned_record("subjects", subject_id)
    cleaned, errors = _validate_subject_form(request.form)
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(url_for("subjects.index"))

    db = get_db()
    try:
        db.execute(
            "UPDATE subjects SET name = ?, code = ?, color = ?, weekly_target_hours = ? "
            "WHERE id = ? AND user_id = ?;",
            (
                cleaned["name"],
                cleaned["code"],
                cleaned["color"],
                cleaned["weekly_target_hours"],
                subject["id"],
                g.user["id"],
            ),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        flash(f'Another subject named "{cleaned["name"]}" already exists.', "danger")
        return redirect(url_for("subjects.index"))

    flash(f'Subject "{cleaned["name"]}" updated.', "success")
    return redirect(url_for("subjects.index"))


@subjects_bp.route("/<int:subject_id>/delete", methods=["POST"])
@login_required
def delete(subject_id: int):
    """Delete a subject owned by the signed-in student (FR-07).

    SQLite foreign keys cascade deletion to its study sessions, assignments,
    and exams while setting `subject_id = NULL` on linked daily tasks.
    """
    subject = get_owned_record("subjects", subject_id)
    db = get_db()
    db.execute(
        "DELETE FROM subjects WHERE id = ? AND user_id = ?;",
        (subject["id"], g.user["id"]),
    )
    db.commit()
    flash(
        f'Subject "{subject["name"]}" deleted along with its sessions, assignments, and exams. '
        "Any linked daily tasks were kept without a subject.",
        "success",
    )
    return redirect(url_for("subjects.index"))
