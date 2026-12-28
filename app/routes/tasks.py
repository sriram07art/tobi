"""Daily Tasks Blueprint (/tasks) — SRS Request FR-16, FR-17.

Dated small to-do items with an optional subject link (`ON DELETE SET NULL`).
"""

from datetime import timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth_utils import get_owned_record, login_required, user_owns_subject
from app.db import get_db
from app.validators import local_now, parse_iso_date, parse_positive_int, utc_now_iso

tasks_bp = Blueprint("tasks", __name__, url_prefix="/tasks")


def _validate_subject_optional(raw_id: str | None, user_id: int) -> tuple[int | None, str | None]:
    if raw_id is None or raw_id.strip() == "":
        return None, None
    sid = parse_positive_int(raw_id)
    if sid is None or not user_owns_subject(sid, user_id):
        return None, "Select one of your subjects or leave it blank."
    return sid, None


@tasks_bp.route("", methods=["GET"])
@login_required
def index():
    """Display daily to-do checklist for a selected date."""
    db = get_db()
    user_id = g.user["id"]
    today = local_now().date()
    selected_date = parse_iso_date(request.args.get("date")) or today

    tasks = db.execute(
        """
        SELECT t.id, t.title, t.task_date, t.is_completed, t.subject_id,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM tasks t
        LEFT JOIN subjects s ON s.id = t.subject_id
        WHERE t.user_id = ? AND t.task_date = ?
        ORDER BY t.is_completed ASC, t.created_at ASC;
        """,
        (user_id, selected_date.isoformat()),
    ).fetchall()

    done_count = sum(1 for t in tasks if t["is_completed"])
    subjects = db.execute(
        "SELECT id, name, code FROM subjects WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()

    return render_template(
        "tasks/index.html",
        active_page="tasks",
        tasks=tasks,
        subjects=subjects,
        done_count=done_count,
        selected_date=selected_date.isoformat(),
        date_label=selected_date.strftime("%A, %d %B %Y"),
        today_iso=today.isoformat(),
        prev_date=(selected_date - timedelta(days=1)).isoformat(),
        next_date=(selected_date + timedelta(days=1)).isoformat(),
    )


@tasks_bp.route("", methods=["POST"])
@login_required
def create():
    """Add a daily task (FR-16)."""
    title = request.form.get("title", "").strip()
    task_date = parse_iso_date(request.form.get("task_date")) or local_now().date()
    subject_id, sub_err = _validate_subject_optional(
        request.form.get("subject_id"), g.user["id"]
    )

    if not title:
        flash("Task title is required.", "danger")
        return redirect(url_for("tasks.index", date=task_date.isoformat()))
    if len(title) > 120:
        flash("Task title must be 120 characters or fewer.", "danger")
        return redirect(url_for("tasks.index", date=task_date.isoformat()))
    if sub_err:
        flash(sub_err, "danger")
        return redirect(url_for("tasks.index", date=task_date.isoformat()))

    db = get_db()
    db.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date, is_completed) "
        "VALUES (?, ?, ?, ?, 0);",
        (g.user["id"], subject_id, title, task_date.isoformat()),
    )
    db.commit()
    flash("Task added.", "success")
    return redirect(url_for("tasks.index", date=task_date.isoformat()))


@tasks_bp.route("/<int:task_id>/edit", methods=["POST"])
@login_required
def edit(task_id: int):
    """Edit a task owned by the signed-in student (FR-17)."""
    existing = get_owned_record("tasks", task_id)
    title = request.form.get("title", "").strip()
    task_date = parse_iso_date(request.form.get("task_date"))
    subject_id, sub_err = _validate_subject_optional(
        request.form.get("subject_id"), g.user["id"]
    )

    return_date = request.form.get("return_date") or existing["task_date"]
    if not title or len(title) > 120:
        flash("Task title must be between 1 and 120 characters.", "danger")
        return redirect(url_for("tasks.index", date=return_date))
    if task_date is None:
        flash("Choose a valid task date.", "danger")
        return redirect(url_for("tasks.index", date=return_date))
    if sub_err:
        flash(sub_err, "danger")
        return redirect(url_for("tasks.index", date=return_date))

    db = get_db()
    db.execute(
        "UPDATE tasks SET title = ?, task_date = ?, subject_id = ? WHERE id = ? AND user_id = ?;",
        (title, task_date.isoformat(), subject_id, existing["id"], g.user["id"]),
    )
    db.commit()
    flash("Task updated.", "success")
    return redirect(url_for("tasks.index", date=task_date.isoformat()))


@tasks_bp.route("/<int:task_id>/toggle", methods=["POST"])
@login_required
def toggle(task_id: int):
    """Toggle a daily task's completion status (FR-17)."""
    existing = get_owned_record("tasks", task_id)
    new_val = 0 if existing["is_completed"] else 1
    completed_at = utc_now_iso() if new_val == 1 else None

    db = get_db()
    db.execute(
        "UPDATE tasks SET is_completed = ?, completed_at = ? WHERE id = ? AND user_id = ?;",
        (new_val, completed_at, existing["id"], g.user["id"]),
    )
    db.commit()
    return redirect(url_for("tasks.index", date=request.form.get("return_date") or existing["task_date"]))


@tasks_bp.route("/<int:task_id>/delete", methods=["POST"])
@login_required
def delete(task_id: int):
    """Delete a daily task owned by the signed-in student (FR-17)."""
    existing = get_owned_record("tasks", task_id)
    db = get_db()
    db.execute(
        "DELETE FROM tasks WHERE id = ? AND user_id = ?;",
        (existing["id"], g.user["id"]),
    )
    db.commit()
    flash("Task deleted.", "success")
    return redirect(url_for("tasks.index", date=request.form.get("return_date") or existing["task_date"]))
