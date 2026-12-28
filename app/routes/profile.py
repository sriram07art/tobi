"""Profile & Settings Blueprint (/profile) — FR-20, FR-21."""

import sqlite3

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from app.auth_utils import (
    login_required,
    validate_email,
    validate_full_name,
    validate_password,
)
from app.db import get_db

profile_bp = Blueprint("profile", __name__, url_prefix="/profile")


@profile_bp.route("", methods=["GET"])
@login_required
def index():
    """Display account details and change-password forms."""
    return render_template(
        "profile/index.html",
        active_page="profile",
        details_errors={},
        password_errors={},
        details_data={
            "full_name": g.user["full_name"],
            "email": g.user["email"],
            "academic_label": g.user["academic_label"] or "",
        },
    )


@profile_bp.route("/details", methods=["POST"])
@login_required
def update_details():
    """Update student's name, optional academic label, and email (FR-20).

    Matches the StudyFlow frontend note: changing your email requires verifying
    your current password first.
    """
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    academic_label = request.form.get("academic_label", "").strip()
    current_password = request.form.get("current_password", "")

    errors: dict[str, str] = {}
    name_err = validate_full_name(full_name)
    if name_err:
        errors["full_name"] = name_err

    email_err = validate_email(email)
    if email_err:
        errors["email"] = email_err

    if len(academic_label) > 60:
        errors["academic_label"] = "Academic label must be 60 characters or fewer."

    db = get_db()
    email_changed = email != g.user["email"].lower()
    if email_changed and "email" not in errors:
        # Require current password verification when changing login email.
        row = db.execute(
            "SELECT password_hash FROM users WHERE id = ?;", (g.user["id"],)
        ).fetchone()
        if not current_password:
            errors["current_password"] = "Enter your current password to change your email."
        elif row is None or not check_password_hash(row["password_hash"], current_password):
            errors["current_password"] = "Current password is incorrect."

        existing = db.execute(
            "SELECT id FROM users WHERE email = ? AND id != ?;", (email, g.user["id"])
        ).fetchone()
        if existing is not None:
            errors["email"] = "Another account already uses this email address."

    if errors:
        return render_template(
            "profile/index.html",
            active_page="profile",
            details_errors=errors,
            password_errors={},
            details_data={
                "full_name": full_name,
                "email": email,
                "academic_label": academic_label,
            },
        ), 400

    try:
        db.execute(
            "UPDATE users SET full_name = ?, email = ?, academic_label = ? WHERE id = ?;",
            (full_name, email, academic_label or None, g.user["id"]),
        )
        db.commit()
    except sqlite3.IntegrityError:
        db.rollback()
        errors["email"] = "Another account already uses this email address."
        return render_template(
            "profile/index.html",
            active_page="profile",
            details_errors=errors,
            password_errors={},
            details_data={
                "full_name": full_name,
                "email": email,
                "academic_label": academic_label,
            },
        ), 400

    flash("Profile details updated.", "success")
    return redirect(url_for("profile.index"))


@profile_bp.route("/password", methods=["POST"])
@login_required
def update_password():
    """Change the student's password after verifying the current one (FR-21)."""
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    errors: dict[str, str] = {}
    db = get_db()
    row = db.execute(
        "SELECT password_hash FROM users WHERE id = ?;", (g.user["id"],)
    ).fetchone()

    if not current_password:
        errors["current_password"] = "Current password is required."
    elif row is None or not check_password_hash(row["password_hash"], current_password):
        errors["current_password"] = "Current password is incorrect."

    pwd_err = validate_password(new_password, field_label="New password")
    if pwd_err:
        errors["new_password"] = pwd_err

    if not confirm_password:
        errors["confirm_password"] = "Please confirm your new password."
    elif new_password and confirm_password != new_password:
        errors["confirm_password"] = "New passwords do not match."

    if errors:
        return render_template(
            "profile/index.html",
            active_page="profile",
            details_errors={},
            password_errors=errors,
            details_data={
                "full_name": g.user["full_name"],
                "email": g.user["email"],
                "academic_label": g.user["academic_label"] or "",
            },
        ), 400

    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?;",
        (generate_password_hash(new_password), g.user["id"]),
    )
    db.commit()
    flash("Password updated successfully.", "success")
    return redirect(url_for("profile.index"))
