"""Automated tests for Phase 5: Security Headers, XSS, CSRF, Logging & Error Pages."""

import logging
import re
from datetime import datetime
from pathlib import Path

import pytest

from app import SensitiveDataFilter, create_app
from app.db import open_connection


def _csrf(client, path="/login") -> str:
    res = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', res.get_data(as_text=True))
    assert match
    return match.group(1)


def _register_and_login(client, name="Asha Patel", email="asha@university.edu", password="Password1"):
    tok = _csrf(client, "/register")
    client.post(
        "/register",
        data={
            "csrf_token": tok,
            "full_name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
    )
    tok = _csrf(client, "/login")
    client.post("/login", data={"csrf_token": tok, "email": email, "password": password})


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_phase5.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def test_security_headers_and_strict_script_csp(client):
    res = client.get("/")
    assert res.status_code == 200
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
    assert res.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"

    csp = res.headers["Content-Security-Policy"]
    script_src = next(p.strip() for p in csp.split(";") if p.strip().startswith("script-src"))
    assert "'unsafe-inline'" not in script_src
    assert "'self'" in script_src


def test_hsts_header_enabled_when_secure_cookies_on(tmp_path: Path):
    secure_app = create_app(
        "testing",
        config_override={
            "DATABASE_PATH": str(tmp_path / "secure.db"),
            "SESSION_COOKIE_SECURE": True,
        },
    )
    res = secure_app.test_client().get("/")
    assert "max-age=31536000" in res.headers.get("Strict-Transport-Security", "")


def test_private_html_pages_are_not_cached(client):
    _register_and_login(client)
    res = client.get("/dashboard")
    assert res.status_code == 200
    assert "no-store" in res.headers.get("Cache-Control", "")


def test_zero_inline_event_handlers_in_templates():
    templates_dir = Path(__file__).resolve().parent.parent / "app" / "templates"
    pattern = re.compile(r"\bon(click|change|submit|load|error)\s*=", re.IGNORECASE)
    offenders = []
    for html_file in templates_dir.rglob("*.html"):
        text = html_file.read_text(encoding="utf-8")
        if pattern.search(text):
            offenders.append(str(html_file))
    assert offenders == [], f"Found inline event handlers violating strict CSP: {offenders}"


def test_friendly_csrf_error_page(client):
    res = client.post("/login", data={"email": "a@u.edu", "password": "Password1"})
    assert res.status_code == 400
    html = res.get_data(as_text=True)
    assert "Form session expired" in html
    assert "Traceback" not in html


def test_friendly_413_payload_too_large_page(tmp_path: Path):
    small_app = create_app(
        "testing",
        config_override={
            "DATABASE_PATH": str(tmp_path / "small.db"),
            "MAX_CONTENT_LENGTH": 128,
        },
    )
    res = small_app.test_client().post("/login", data={"email": "x" * 500})
    assert res.status_code == 413
    assert "Request too large" in res.get_data(as_text=True)


def test_friendly_500_error_page_without_stack_trace(tmp_path: Path):
    fault_app = create_app(
        "testing",
        config_override={
            "DATABASE_PATH": str(tmp_path / "fault.db"),
            "PROPAGATE_EXCEPTIONS": False,
        },
    )

    @fault_app.route("/__boom_test")
    def _boom():
        raise RuntimeError("secret internal failure")

    res = fault_app.test_client().get("/__boom_test")
    assert res.status_code == 500
    html = res.get_data(as_text=True)
    assert "Something went wrong" in html
    assert "secret internal failure" not in html


def test_xss_payloads_are_escaped_everywhere(client, db_path: Path):
    payload = "<script>alert('xss')</script>"
    _register_and_login(client, name="Asha Patel", email="asha@university.edu", password="Password1")
    tok = _csrf(client, "/subjects")
    today = datetime.now().strftime("%Y-%m-%d")

    client.post("/subjects", data={"csrf_token": tok, "name": payload, "code": "XS1"})
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects;").fetchone()["id"]
    conn.close()

    client.post(
        "/planner/sessions",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "topic": payload,
            "session_date": today,
            "start_time": "10:00",
            "end_time": "11:00",
        },
    )
    client.post(
        "/assignments",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": payload,
            "description": payload,
            "due_date": today,
            "priority": "High",
        },
    )
    client.post(
        "/exams",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": payload,
            "exam_date": today,
            "exam_time": "23:59",
            "syllabus_notes": payload,
        },
    )
    client.post(
        "/tasks",
        data={"csrf_token": tok, "title": payload, "task_date": today, "subject_id": str(sid)},
    )

    for url in ("/dashboard", "/subjects", "/planner", "/assignments", "/exams", "/tasks", "/progress"):
        html = client.get(url).get_data(as_text=True)
        assert payload not in html, f"Unescaped XSS payload found on {url}"
        assert "&lt;script&gt;" in html, f"Expected escaped text on {url}"


def test_sensitive_data_log_filter_redacts_secrets():
    flt = SensitiveDataFilter()
    record = logging.LogRecord(
        name="studyflow",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed auth password=MySecret123 csrf_token=abc999 secret_key=topsecret",
        args=(),
        exc_info=None,
    )
    assert flt.filter(record) is True
    rendered = record.getMessage()
    assert "MySecret123" not in rendered
    assert "abc999" not in rendered
    assert "topsecret" not in rendered
    assert "password=[REDACTED]" in rendered
    assert "csrf_token=[REDACTED]" in rendered
    assert "secret_key=[REDACTED]" in rendered
