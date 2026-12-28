"""Automated verification tests for Phase 2: Authentication & Authorization."""

import re
from pathlib import Path

import pytest
from werkzeug.exceptions import NotFound

from app import create_app
from app.auth_utils import get_owned_record, is_safe_redirect, user_owns_subject
from app.db import open_connection


def _extract_csrf(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "Expected a hidden csrf_token field in the form."
    return match.group(1)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_auth.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def _register(client, full_name="Asha Patel", email="asha@university.edu", password="Password1", confirm="Password1"):
    page = client.get("/register")
    token = _extract_csrf(page.get_data(as_text=True))
    return client.post(
        "/register",
        data={
            "csrf_token": token,
            "full_name": full_name,
            "email": email,
            "password": password,
            "confirm_password": confirm,
        },
        follow_redirects=False,
    )


def _login(client, email="asha@university.edu", password="Password1", next_url=""):
    url = f"/login?next={next_url}" if next_url else "/login"
    page = client.get(url)
    token = _extract_csrf(page.get_data(as_text=True))
    data = {"csrf_token": token, "email": email, "password": password}
    if next_url:
        data["next"] = next_url
    return client.post("/login", data=data, follow_redirects=False)


# ---------------------------------------------------------------------------
# Registration (FR-01, TC-01, NFR-03)
# ---------------------------------------------------------------------------

def test_register_creates_hashed_user_and_redirects_to_login(client, db_path: Path):
    res = _register(client)
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/login")

    conn = open_connection(db_path)
    user = conn.execute("SELECT full_name, email, password_hash FROM users;").fetchone()
    conn.close()

    assert user is not None
    assert user["full_name"] == "Asha Patel"
    assert user["email"] == "asha@university.edu"
    assert user["password_hash"] != "Password1"
    assert user["password_hash"].startswith(("scrypt:", "pbkdf2:"))


def test_register_rejects_duplicate_email_case_insensitive(client):
    first = _register(client, email="asha@university.edu")
    assert first.status_code == 302

    second = _register(client, full_name="Another", email="ASHA@university.edu")
    assert second.status_code == 200
    assert "An account with this email already exists." in second.get_data(as_text=True)


@pytest.mark.parametrize(
    "full_name,email,password,confirm,expected_error",
    [
        ("", "a@u.edu", "Password1", "Password1", "Full name is required."),
        ("Asha", "not-an-email", "Password1", "Password1", "Enter a valid email address."),
        ("Asha", "a@u.edu", "Ab1", "Ab1", "Password must be at least 8 characters long."),
        ("Asha", "a@u.edu", "onlyletters", "onlyletters", "at least one letter and one number"),
        ("Asha", "a@u.edu", "123456789", "123456789", "at least one letter and one number"),
        ("Asha", "a@u.edu", "Password1", "Password2", "Passwords do not match."),
    ],
)
def test_register_validation_errors(client, full_name, email, password, confirm, expected_error):
    res = _register(client, full_name=full_name, email=email, password=password, confirm=confirm)
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert expected_error in html
    # Never echo back submitted passwords into the rendered HTML.
    if password and len(password) >= 6:
        assert f'value="{password}"' not in html


# ---------------------------------------------------------------------------
# Login & Logout (FR-02, FR-22, TC-02, NFR-05, NFR-06)
# ---------------------------------------------------------------------------

def test_login_wrong_password_and_unknown_email_give_same_generic_error(client):
    _register(client)

    wrong_pw = _login(client, email="asha@university.edu", password="WrongPassword1")
    unknown = _login(client, email="nobody@university.edu", password="Password1")

    assert wrong_pw.status_code == 200
    assert unknown.status_code == 200
    assert "Invalid email or password." in wrong_pw.get_data(as_text=True)
    assert "Invalid email or password." in unknown.get_data(as_text=True)

    # Confirm no session was granted.
    assert client.get("/dashboard").status_code == 302


def test_login_dashboard_cookie_flags_and_logout(client):
    _register(client)
    login_res = _login(client, email="ASHA@university.edu", password="Password1")
    assert login_res.status_code == 302
    assert login_res.headers["Location"].endswith("/dashboard")

    # Cookie must carry HttpOnly and SameSite=Lax.
    set_cookie = login_res.headers.get("Set-Cookie", "")
    assert "HttpOnly" in set_cookie
    assert "SameSite=Lax" in set_cookie

    dash = client.get("/dashboard")
    assert dash.status_code == 200
    html = dash.get_data(as_text=True)
    assert "Hello, Asha" in html
    assert "asha@university.edu" in html
    # Ensure no fake dashboard counts appear for a new account.
    assert "scrypt:" not in html

    # Signed-in users visiting / or /login redirect to /dashboard.
    assert client.get("/").status_code == 302
    assert client.get("/login").status_code == 302
    assert client.get("/register").status_code == 302

    # Logout via GET is rejected (POST-only for CSRF protection).
    assert client.get("/logout").status_code == 405

    # Logout via POST with CSRF clears the session.
    token = _extract_csrf(html)
    out = client.post("/logout", data={"csrf_token": token}, follow_redirects=False)
    assert out.status_code == 302
    assert out.headers["Location"].endswith("/login")
    assert client.get("/dashboard").status_code == 302


def test_missing_csrf_token_is_rejected(client):
    assert client.post("/register", data={"full_name": "X"}).status_code == 400
    assert client.post("/login", data={"email": "x@u.edu", "password": "Password1"}).status_code == 400

    _register(client)
    _login(client)
    assert client.post("/logout", data={}).status_code == 400


# ---------------------------------------------------------------------------
# Authorization & Ownership Helpers (FR-03, TC-10)
# ---------------------------------------------------------------------------

def test_protected_route_redirects_and_blocks_open_redirects(client):
    res = client.get("/dashboard", follow_redirects=False)
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]
    assert "next=/dashboard" in res.headers["Location"]

    assert is_safe_redirect("/dashboard") is True
    assert is_safe_redirect("https://evil.example") is False
    assert is_safe_redirect("//evil.example") is False
    assert is_safe_redirect("/\\evil.example") is False
    assert is_safe_redirect("javascript:alert(1)") is False

    _register(client)
    bad_next = _login(client, next_url="https://evil.example/phish")
    assert bad_next.status_code == 302
    assert bad_next.headers["Location"].endswith("/dashboard")


def test_ownership_helpers_block_cross_user_access(app, db_path: Path):
    conn = open_connection(db_path)
    u1 = conn.execute(
        "INSERT INTO users (full_name, email, password_hash) VALUES ('User One', 'u1@u.edu', 'hash1');"
    ).lastrowid
    u2 = conn.execute(
        "INSERT INTO users (full_name, email, password_hash) VALUES ('User Two', 'u2@u.edu', 'hash2');"
    ).lastrowid
    sub1 = conn.execute(
        "INSERT INTO subjects (user_id, name, code) VALUES (?, 'DBMS', 'CS-304');",
        (u1,),
    ).lastrowid
    conn.commit()
    conn.close()

    with app.app_context():
        assert user_owns_subject(sub1, user_id=u1) is True
        assert user_owns_subject(sub1, user_id=u2) is False
        assert get_owned_record("subjects", sub1, user_id=u1)["name"] == "DBMS"

        # Another user requesting u1's record receives 404 (TC-10).
        with pytest.raises(NotFound):
            get_owned_record("subjects", sub1, user_id=u2)

        # Unsupported table names are rejected immediately.
        with pytest.raises(ValueError, match="Unsupported owned table"):
            get_owned_record("users", u1, user_id=u1)


def test_deleted_user_session_is_cleared_automatically(client, db_path: Path):
    _register(client)
    _login(client)
    assert client.get("/dashboard").status_code == 200

    conn = open_connection(db_path)
    conn.execute("DELETE FROM users WHERE email = 'asha@university.edu';")
    conn.commit()
    conn.close()

    res = client.get("/dashboard", follow_redirects=False)
    assert res.status_code == 302
    assert "/login" in res.headers["Location"]


def test_sql_injection_like_input_in_login_email_is_safe(client):
    res = _login(client, email="' OR 1=1 --", password="Password1")
    assert res.status_code == 200
    assert client.get("/dashboard").status_code == 302
