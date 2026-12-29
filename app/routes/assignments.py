"""Assignments Blueprint (/assignments) — FR-08, FR-09, FR-10, FR-11."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.auth_utils import get_owned_record, login_required, user_owns_subject
from app.db import get_db
from app.validators import (
    ASSIGNMENT_PRIORITIES,
    ASSIGNMENT_STATUSES,
    escape_like,
    format_date_part,
    format_human_datetime,
    format_time_part,
    local_now_iso,
    parse_iso_date,
    parse_iso_time,
    parse_positive_int,
    utc_now_iso,
)

assignments_bp = Blueprint("assignments", __name__, url_prefix="/assignments")


def _validate_assignment_form(form, user_id: int) -> tuple[dict, dict[str, str]]:
    subject_id = parse_positive_int(form.get("subject_id"))
    title = form.get("title", "").strip()
    description = form.get("description", "").strip()
    due_date = parse_iso_date(form.get("due_date"))
    due_time_raw = form.get("due_time", "").strip() or "23:59"
    due_time = parse_iso_time(due_time_raw)
    priority = form.get("priority", "Medium").strip() or "Medium"
    status = form.get("status", "Not started").strip() or "Not started"

    errors: dict[str, str] = {}
    if subject_id is None or not user_owns_subject(subject_id, user_id):
        errors["subject_id"] = "Select one of your subjects."
    if not title:
        errors["title"] = "Assignment title is required."
    elif len(title) > 120:
        errors["title"] = "Assignment title must be 120 characters or fewer."
    if len(description) > 2000:
        errors["description"] = "Description must be 2000 characters or fewer."
    if due_date is None:
        errors["due_date"] = "Choose a valid due date."
    if due_time is None:
        errors["due_time"] = "Enter a valid due time."
    if priority not in ASSIGNMENT_PRIORITIES:
        errors["priority"] = "Choose Low, Medium, or High priority."
    if status not in ASSIGNMENT_STATUSES:
        status = "Not started"

    due_at = (
        f"{due_date.isoformat()}T{due_time.strftime('%H:%M')}"
        if due_date and due_time
        else ""
    )

    cleaned = {
        "subject_id": subject_id,
        "title": title,
        "description": description or None,
        "due_at": due_at,
        "priority": priority,
        "status": status,
    }
    return cleaned, errors


@assignments_bp.route("", methods=["GET"])
@login_required
def index():
    """List assignments with search, subject/priority/status filters, and sorting (FR-11)."""
    db = get_db()
    user_id = g.user["id"]
    now_iso = local_now_iso()

    search = request.args.get("q", "").strip()
    subject_filter = parse_positive_int(request.args.get("subject_id"))
    priority_filter = request.args.get("priority", "").strip()
    status_filter = request.args.get("status", "all").strip() or "all"
    sort = request.args.get("sort", "due").strip() or "due"

    where_clauses = ["a.user_id = ?"]
    params: list = [user_id]

    if search:
        where_clauses.append("(a.title LIKE ? ESCAPE '\\' OR COALESCE(a.description, '') LIKE ? ESCAPE '\\')")
        like = f"%{escape_like(search)}%"
        params.extend([like, like])

    if subject_filter:
        where_clauses.append("a.subject_id = ?")
        params.append(subject_filter)

    if priority_filter in ASSIGNMENT_PRIORITIES:
        where_clauses.append("a.priority = ?")
        params.append(priority_filter)
    else:
        priority_filter = ""

    if status_filter == "overdue":
        where_clauses.append("a.status != 'Completed' AND a.due_at < ?")
        params.append(now_iso)
    elif status_filter in ASSIGNMENT_STATUSES:
        where_clauses.append("a.status = ?")
        params.append(status_filter)
    else:
        status_filter = "all"

    order_map = {
        "due": "CASE WHEN a.status = 'Completed' THEN 1 ELSE 0 END ASC, a.due_at ASC",
        "priority": (
            "CASE WHEN a.status = 'Completed' THEN 1 ELSE 0 END ASC, "
            "CASE a.priority WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END ASC, a.due_at ASC"
        ),
        "title": "a.title COLLATE NOCASE ASC",
    }
    order_sql = order_map.get(sort, order_map["due"])
    sort = sort if sort in order_map else "due"

    rows = db.execute(
        f"""
        SELECT a.id, a.subject_id, a.title, a.description, a.due_at, a.priority, a.status,
               a.completed_at, s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM assignments a
        JOIN subjects s ON s.id = a.subject_id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY {order_sql};
        """,
        params,
    ).fetchall()

    assignments = []
    for r in rows:
        item = dict(r)
        item["is_overdue"] = r["status"] != "Completed" and r["due_at"] < now_iso
        item["due_display"] = format_human_datetime(r["due_at"])
        item["due_date"] = format_date_part(r["due_at"])
        item["due_time"] = format_time_part(r["due_at"])
        assignments.append(item)

    # Real summary counts across ALL user assignments (unfiltered).
    summary = db.execute(
        """
        SELECT
            SUM(CASE WHEN status != 'Completed' THEN 1 ELSE 0 END) AS active_count,
            SUM(CASE WHEN status != 'Completed' AND due_at < ? THEN 1 ELSE 0 END) AS overdue_count
        FROM assignments
        WHERE user_id = ?;
        """,
        (now_iso, user_id),
    ).fetchone()

    subjects = db.execute(
        "SELECT id, name, code, color FROM subjects WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()

    return render_template(
        "assignments/index.html",
        active_page="assignments",
        assignments=assignments,
        subjects=subjects,
        active_count=summary["active_count"] or 0,
        overdue_count=summary["overdue_count"] or 0,
        search=search,
        subject_filter=subject_filter,
        priority_filter=priority_filter,
        status_filter=status_filter,
        sort=sort,
        priorities=ASSIGNMENT_PRIORITIES,
        statuses=ASSIGNMENT_STATUSES,
        default_due_date=format_date_part(now_iso),
    )


def _assignments_return_url(form) -> str:
    """Return a safe /assignments URL preserving validated active filters and sort."""
    params: dict[str, str | int] = {}
    q = (form.get("return_q") or "").strip()[:120]
    if q:
        params["q"] = q
    subject_id = parse_positive_int(form.get("return_subject_id"))
    if subject_id is not None:
        params["subject_id"] = subject_id
    priority = (form.get("return_priority") or "").strip()
    if priority in ASSIGNMENT_PRIORITIES:
        params["priority"] = priority
    status = (form.get("return_status") or "").strip()
    if status == "overdue" or status in ASSIGNMENT_STATUSES:
        params["status"] = status
    sort = (form.get("return_sort") or "").strip()
    if sort in ("priority", "title"):
        params["sort"] = sort
    return url_for("assignments.index", **params)


@assignments_bp.route("", methods=["POST"])
@login_required
def create():
    """Create a new assignment (FR-08)."""
    cleaned, errors = _validate_assignment_form(request.form, g.user["id"])
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(_assignments_return_url(request.form))

    db = get_db()
    db.execute(
        "INSERT INTO assignments (user_id, subject_id, title, description, due_at, priority, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'Not started');",
        (
            g.user["id"],
            cleaned["subject_id"],
            cleaned["title"],
            cleaned["description"],
            cleaned["due_at"],
            cleaned["priority"],
        ),
    )
    db.commit()
    flash(f'Assignment "{cleaned["title"]}" added.', "success")
    return redirect(_assignments_return_url(request.form))


@assignments_bp.route("/<int:assignment_id>/edit", methods=["POST"])
@login_required
def edit(assignment_id: int):
    """Edit an existing assignment owned by the signed-in student (FR-09)."""
    existing = get_owned_record("assignments", assignment_id)
    cleaned, errors = _validate_assignment_form(request.form, g.user["id"])
    if errors:
        for msg in errors.values():
            flash(msg, "danger")
        return redirect(_assignments_return_url(request.form))

    completed_at = existing["completed_at"]
    if cleaned["status"] == "Completed" and not completed_at:
        completed_at = utc_now_iso()
    elif cleaned["status"] != "Completed":
        completed_at = None

    db = get_db()
    db.execute(
        """
        UPDATE assignments
        SET subject_id = ?, title = ?, description = ?, due_at = ?,
            priority = ?, status = ?, completed_at = ?
        WHERE id = ? AND user_id = ?;
        """,
        (
            cleaned["subject_id"],
            cleaned["title"],
            cleaned["description"],
            cleaned["due_at"],
            cleaned["priority"],
            cleaned["status"],
            completed_at,
            existing["id"],
            g.user["id"],
        ),
    )
    db.commit()
    flash(f'Assignment "{cleaned["title"]}" updated.', "success")
    return redirect(_assignments_return_url(request.form))


@assignments_bp.route("/<int:assignment_id>/status", methods=["POST"])
@login_required
def update_status(assignment_id: int):
    """Update assignment status and set/clear `completed_at` (FR-10)."""
    existing = get_owned_record("assignments", assignment_id)
    requested = request.form.get("status", "").strip()
    if requested == "toggle":
        new_status = "Not started" if existing["status"] == "Completed" else "Completed"
    elif requested in ASSIGNMENT_STATUSES:
        new_status = requested
    else:
        flash("Invalid assignment status.", "danger")
        return redirect(_assignments_return_url(request.form))

    completed_at = utc_now_iso() if new_status == "Completed" else None
    db = get_db()
    db.execute(
        "UPDATE assignments SET status = ?, completed_at = ? WHERE id = ? AND user_id = ?;",
        (new_status, completed_at, existing["id"], g.user["id"]),
    )
    db.commit()
    flash(f'Assignment marked as "{new_status}".', "success")
    return redirect(_assignments_return_url(request.form))


@assignments_bp.route("/<int:assignment_id>/delete", methods=["POST"])
@login_required
def delete(assignment_id: int):
    """Delete an assignment owned by the signed-in student (FR-09)."""
    existing = get_owned_record("assignments", assignment_id)
    db = get_db()
    db.execute(
        "DELETE FROM assignments WHERE id = ? AND user_id = ?;",
        (existing["id"], g.user["id"]),
    )
    db.commit()
    flash(f'Assignment "{existing["title"]}" deleted.', "success")
    return redirect(_assignments_return_url(request.form))
