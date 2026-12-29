"""Authentication, session, and ownership-enforcement helpers.

Every private route uses `@login_required` and scopes every SQL query by
`g.user["id"]`. Returning 404 for another user's record ID prevents attackers
from discovering whether someone else's record exists (SRS FR-03, TC-10).
"""

import re
from functools import wraps
from urllib.parse import urlsplit

from flask import abort, flash, g, jsonify, redirect, request, session, url_for

from app.db import get_db

# Tables that carry `user_id` ownership — strict allowlist for safe SQL formatting.
OWNED_TABLES = frozenset(
    {"subjects", "study_sessions", "assignments", "exams", "tasks", "focus_sessions"}
)

# Simple, reliable email check (matches browser email rules without being overly strict).
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
LETTER_RE = re.compile(r"[A-Za-z]")
DIGIT_RE = re.compile(r"\d")


def is_safe_redirect(target: str | None) -> bool:
    """Allow only relative internal redirect URLs (prevents open redirects)."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return False
    parsed = urlsplit(target)
    return not parsed.scheme and not parsed.netloc


def validate_email(email: str) -> str | None:
    """Return an error message if email is invalid, else None."""
    if not email:
        return "Email is required."
    if len(email) > 254:
        return "Email must be 254 characters or fewer."
    if not EMAIL_RE.match(email):
        return "Enter a valid email address."
    return None


def validate_password(password: str, field_label: str = "Password") -> str | None:
    """Enforce the StudyFlow rule: 8 to 64 characters with a letter and a number."""
    if not password:
        return f"{field_label} is required."
    if len(password) < 8:
        return f"{field_label} must be at least 8 characters long."
    if len(password) > 64:
        return f"{field_label} must be 64 characters or fewer."
    if not LETTER_RE.search(password) or not DIGIT_RE.search(password):
        return f"{field_label} must include at least one letter and one number."
    return None


def validate_full_name(name: str) -> str | None:
    """Validate student full name (1..50 characters)."""
    if not name:
        return "Full name is required."
    if len(name) > 50:
        return "Full name must be 50 characters or fewer."
    return None


def get_current_user():
    """Fetch the currently signed-in user without exposing `password_hash`."""
    user_id = session.get("user_id")
    if user_id is None:
        return None
    db = get_db()
    return db.execute(
        "SELECT id, full_name, email, academic_label, created_at "
        "FROM users WHERE id = ?;",
        (user_id,),
    ).fetchone()


def login_required(view):
    """Protect a route so only authenticated students can access it."""

    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if g.user is None:
            if request.accept_mimetypes.best == "application/json" and not request.accept_mimetypes.accept_html:
                return jsonify({"error": "Authentication required."}), 401
            flash("Please log in to continue.", "info")
            next_url = request.full_path if request.query_string else request.path
            if is_safe_redirect(next_url):
                return redirect(url_for("auth.login", next=next_url))
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped_view


def get_owned_record(table: str, record_id: int, user_id: int | None = None):
    """Return a row owned by the logged-in user, or abort with 404.

    Never accepts arbitrary table names; checks `OWNED_TABLES` allowlist first.
    """
    if table not in OWNED_TABLES:
        raise ValueError(f"Unsupported owned table: {table}")
    if user_id is None:
        if g.user is None:
            abort(401)
        user_id = g.user["id"]

    db = get_db()
    row = db.execute(
        f"SELECT * FROM {table} WHERE id = ? AND user_id = ?;",
        (record_id, user_id),
    ).fetchone()
    if row is None:
        abort(404)
    return row


def user_owns_subject(subject_id: int, user_id: int | None = None) -> bool:
    """Return True if `subject_id` exists and belongs to `user_id`."""
    if user_id is None:
        if g.user is None:
            return False
        user_id = g.user["id"]
    db = get_db()
    row = db.execute(
        "SELECT 1 FROM subjects WHERE id = ? AND user_id = ?;",
        (subject_id, user_id),
    ).fetchone()
    return row is not None
