"""Authentication Blueprint (/register, /login, /logout).

Implements:
- FR-01: User registration with server-side validation and salted password hash.
- FR-02: Login verifying password hash with generic invalid-credentials message.
- FR-22: Logout clearing the session completely (POST-only, CSRF-protected).
"""

import sqlite3

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from app.auth_utils import (
    get_current_user,
    is_safe_redirect,
    login_required,
    validate_email,
    validate_full_name,
    validate_password,
)
from app.db import get_db

auth_bp = Blueprint("auth", __name__)


@auth_bp.before_app_request
def load_logged_in_user() -> None:
    """Attach the signed-in student (without password_hash) to `g.user`."""
    g.user = get_current_user()
    if session.get("user_id") is not None and g.user is None:
        # User record was deleted while a cookie was still active.
        session.clear()


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Create a new student account (FR-01)."""
    if g.user is not None:
        return redirect(url_for("dashboard.index"))

    errors: dict[str, str] = {}
    form_data = {"full_name": "", "email": ""}

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {"full_name": full_name, "email": email}

        name_err = validate_full_name(full_name)
        if name_err:
            errors["full_name"] = name_err

        email_err = validate_email(email)
        if email_err:
            errors["email"] = email_err

        pwd_err = validate_password(password)
        if pwd_err:
            errors["password"] = pwd_err

        if not confirm_password:
            errors["confirm_password"] = "Please confirm your password."
        elif password and confirm_password != password:
            errors["confirm_password"] = "Passwords do not match."

        db = get_db()
        if "email" not in errors:
            existing = db.execute(
                "SELECT id FROM users WHERE email = ?;", (email,)
            ).fetchone()
            if existing is not None:
                errors["email"] = "An account with this email already exists."

        if not errors:
            password_hash = generate_password_hash(password)
            try:
                db.execute(
                    "INSERT INTO users (full_name, email, password_hash) "
                    "VALUES (?, ?, ?);",
                    (full_name, email, password_hash),
                )
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                errors["email"] = "An account with this email already exists."
            else:
                current_app.logger.info("New student account registered.")
                flash("Account created successfully. Please log in.", "success")
                return redirect(url_for("auth.login"))

    return render_template("auth/register.html", errors=errors, form_data=form_data)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate an existing student account (FR-02)."""
    if g.user is not None:
        return redirect(url_for("dashboard.index"))

    errors: dict[str, str] = {}
    form_data = {"email": ""}
    next_url = request.args.get("next", "")

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        next_url = request.form.get("next", "")
        form_data = {"email": email}

        email_err = validate_email(email)
        if email_err:
            errors["email"] = email_err

        if not password:
            errors["password"] = "Password is required."

        if not errors:
            db = get_db()
            user = db.execute(
                "SELECT id, full_name, email, password_hash "
                "FROM users WHERE email = ?;",
                (email,),
            ).fetchone()

            # Use a single generic error message to prevent account enumeration (FR-02).
            if user is None or not check_password_hash(user["password_hash"], password):
                errors["general"] = "Invalid email or password."
                current_app.logger.warning("Failed login attempt.")
            else:
                # Clear prior session before setting user_id to prevent session fixation.
                session.clear()
                session["user_id"] = user["id"]
                session.permanent = True
                current_app.logger.info("Student logged in (user_id=%s).", user["id"])

                target = next_url if is_safe_redirect(next_url) else url_for("dashboard.index")
                return redirect(target)

    return render_template(
        "auth/login.html",
        errors=errors,
        form_data=form_data,
        next_url=next_url if is_safe_redirect(next_url) else "",
    )


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    """End the student's authenticated session (FR-22). POST-only for CSRF safety."""
    user_id = g.user["id"]
    session.clear()
    current_app.logger.info("Student logged out (user_id=%s).", user_id)
    flash("You have been logged out.", "success")
    return redirect(url_for("auth.login"))
