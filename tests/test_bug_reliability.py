"""Regression tests for Phases 1–7 reliability and bug-fix improvements."""

import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app import create_app
from app.db import open_connection
from app.routes.focus import _format_completed_time
from app.services.analytics import _exam_countdown_label, get_dashboard_data, get_progress_data
from app.validators import escape_like, local_now


def _csrf(client, path="/login") -> str:
    res = client.get(path)
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', res.get_data(as_text=True))
    assert match, f"No CSRF token found at {path}"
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
    res = client.post(
        "/login",
        data={"csrf_token": tok, "email": email, "password": password},
        follow_redirects=False,
    )
    assert res.status_code == 302


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_reliability.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


# ---------------------------------------------------------------------------
# Phase 1: Double logout / stale tab / expired session CSRF handling
# ---------------------------------------------------------------------------

def test_logout_double_submit_and_stale_session_graceful_redirect(app, client):
    _register_and_login(client)
    tok = _csrf(client, "/dashboard")

    # 1. Normal logout succeeds and clears session.
    r1 = client.post("/logout", data={"csrf_token": tok}, follow_redirects=False)
    assert r1.status_code == 302
    assert r1.headers["Location"].endswith("/login")

    # 2. Second (double-click / stale tab) logout redirects cleanly instead of 400.
    r2 = client.post("/logout", data={"csrf_token": tok}, follow_redirects=False)
    assert r2.status_code == 302
    assert r2.headers["Location"].endswith("/login")
    page = client.get("/login").get_data(as_text=True)
    assert "already been logged out" in page

    # 3. Unauthenticated expired-session POST /logout redirects cleanly.
    anon = app.test_client()
    r3 = anon.post("/logout", data={"csrf_token": "expired-token"}, follow_redirects=False)
    assert r3.status_code == 302
    assert r3.headers["Location"].endswith("/login")

    # 4. Logged-in user submitting missing/invalid CSRF on /logout or other routes is STILL 400.
    _register_and_login(client, email="asha2@university.edu")
    assert client.post("/logout", data={"csrf_token": "forged"}).status_code == 400
    assert client.post("/subjects", data={"name": "Bad CSRF"}).status_code == 400
    assert client.post("/assignments", data={"title": "Bad CSRF"}).status_code == 400
    assert client.post("/tasks", data={"title": "Bad CSRF"}).status_code == 400
    assert client.post("/exams", data={"title": "Bad CSRF"}).status_code == 400
    assert client.post("/focus/complete", json={"mode": "focus"}).status_code == 400


# ---------------------------------------------------------------------------
# Phase 2: IST (Asia/Kolkata) timezone consistency
# ---------------------------------------------------------------------------

def test_local_now_and_focus_time_use_ist():
    now = local_now()
    assert now.tzinfo is not None
    assert str(now.tzinfo) == "Asia/Kolkata"
    assert now.utcoffset().total_seconds() == 5.5 * 3600

    # Midnight & 05:29 / 05:30 UTC conversion checks into IST.
    ist = ZoneInfo("Asia/Kolkata")
    assert datetime(2026, 12, 29, 18, 29, tzinfo=timezone.utc).astimezone(ist).date().isoformat() == "2026-12-29"
    assert datetime(2026, 12, 29, 18, 30, tzinfo=timezone.utc).astimezone(ist).date().isoformat() == "2026-12-30"
    assert datetime(2026, 12, 29, 5, 29, tzinfo=timezone.utc).astimezone(ist).strftime("%H:%M") == "10:59"
    assert datetime(2026, 12, 29, 5, 30, tzinfo=timezone.utc).astimezone(ist).strftime("%H:%M") == "11:00"

    # Focus completed time formats UTC ISO string into IST (+05:30).
    assert _format_completed_time("2026-12-29T10:15:00Z") == "15:45"
    assert _format_completed_time("2026-12-29T18:45:00Z") == "00:15"


def test_exams_and_dashboard_classify_today_upcoming_past_in_ist(client, db_path: Path, monkeypatch):
    _register_and_login(client)
    conn = open_connection(db_path)
    uid = conn.execute("SELECT id FROM users WHERE email = 'asha@university.edu';").fetchone()["id"]
    sid = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color, weekly_target_hours) VALUES (?, ?, ?, ?, ?);",
        (uid, "Physics", "PH101", "#3B82F6", 4.0),
    ).lastrowid
    # 18:45 UTC = 00:15 IST next day (2026-12-30).
    fixed_now = datetime(2026, 12, 30, 0, 15, tzinfo=ZoneInfo("Asia/Kolkata"))
    conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at) VALUES (?, ?, ?, ?);",
        (uid, sid, "Past IST Exam", "2026-12-29T23:55"),
    )
    conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at) VALUES (?, ?, ?, ?);",
        (uid, sid, "Today IST Exam", "2026-12-30T09:30"),
    )
    conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at) VALUES (?, ?, ?, ?);",
        (uid, sid, "Future IST Exam", "2027-01-05T10:00"),
    )
    conn.commit()

    dash = get_dashboard_data(conn, uid, now=fixed_now)
    conn.close()

    assert dash["today_label"] == "Wednesday, 30 December 2026"
    assert dash["next_exam"]["title"] == "Today IST Exam"
    assert dash["next_exam"]["countdown"] == "Today"

    monkeypatch.setattr("app.routes.exams.local_now", lambda: fixed_now)
    up_html = client.get("/exams?scope=upcoming").get_data(as_text=True)
    assert "Today IST Exam" in up_html
    assert "Future IST Exam" in up_html
    assert "Past IST Exam" not in up_html

    past_html = client.get("/exams?scope=past").get_data(as_text=True)
    assert "Past IST Exam" in past_html
    assert "Today IST Exam" not in past_html


# ---------------------------------------------------------------------------
# Phase 3: Preserve active filters and tabs safely (no open redirects)
# ---------------------------------------------------------------------------

def test_exams_preserves_scope_and_blocks_open_redirect(client, db_path: Path):
    _register_and_login(client)
    conn = open_connection(db_path)
    uid = conn.execute("SELECT id FROM users WHERE email = 'asha@university.edu';").fetchone()["id"]
    sid = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color) VALUES (?, ?, ?, ?);",
        (uid, "Math", "MA101", "#8B5CF6"),
    ).lastrowid
    past_id = conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at) VALUES (?, ?, ?, ?);",
        (uid, sid, "Old Midterm", "2025-05-01T09:00"),
    ).lastrowid
    conn.commit()
    conn.close()

    tok = _csrf(client, "/exams?scope=past")
    # Edit on past tab keeps scope=past.
    edit_res = client.post(
        f"/exams/{past_id}/edit",
        data={
            "csrf_token": tok,
            "return_scope": "past",
            "subject_id": str(sid),
            "title": "Old Midterm Updated",
            "exam_date": "2025-05-01",
            "exam_time": "09:30",
        },
        follow_redirects=False,
    )
    assert edit_res.status_code == 302
    assert edit_res.headers["Location"].endswith("/exams?scope=past")

    # Unsafe return_scope ignored safely.
    bad_scope = client.post(
        f"/exams/{past_id}/edit",
        data={
            "csrf_token": tok,
            "return_scope": "https://evil.example",
            "subject_id": str(sid),
            "title": "Old Midterm Safe",
            "exam_date": "2025-05-01",
            "exam_time": "09:30",
        },
        follow_redirects=False,
    )
    assert bad_scope.status_code == 302
    assert bad_scope.headers["Location"].endswith("/exams")

    # Delete on past tab keeps scope=past.
    del_res = client.post(
        f"/exams/{past_id}/delete",
        data={"csrf_token": tok, "return_scope": "past"},
        follow_redirects=False,
    )
    assert del_res.status_code == 302
    assert del_res.headers["Location"].endswith("/exams?scope=past")


def test_assignments_preserves_multiple_filters_after_edit_toggle_delete(client, db_path: Path):
    _register_and_login(client)
    conn = open_connection(db_path)
    uid = conn.execute("SELECT id FROM users WHERE email = 'asha@university.edu';").fetchone()["id"]
    sid = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color) VALUES (?, ?, ?, ?);",
        (uid, "DBMS", "CS303", "#EC4899"),
    ).lastrowid
    aid = conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at, priority, status) "
        "VALUES (?, ?, ?, ?, ?, ?);",
        (uid, sid, "API Lab", "2025-12-01T23:59", "High", "Not started"),
    ).lastrowid
    conn.commit()
    conn.close()

    tok = _csrf(client, "/assignments")
    filter_fields = {
        "return_q": "API",
        "return_subject_id": str(sid),
        "return_priority": "High",
        "return_status": "overdue",
        "return_sort": "priority",
    }

    # Edit preserves all filters.
    r_edit = client.post(
        f"/assignments/{aid}/edit",
        data={
            "csrf_token": tok,
            **filter_fields,
            "subject_id": str(sid),
            "title": "API Lab v2",
            "due_date": "2025-12-01",
            "due_time": "23:59",
            "priority": "High",
            "status": "In progress",
        },
        follow_redirects=False,
    )
    loc = r_edit.headers["Location"]
    assert r_edit.status_code == 302
    for frag in ("q=API", f"subject_id={sid}", "priority=High", "status=overdue", "sort=priority"):
        assert frag in loc

    # Toggle preserves filters.
    r_toggle = client.post(
        f"/assignments/{aid}/status",
        data={"csrf_token": tok, **filter_fields, "status": "toggle"},
        follow_redirects=False,
    )
    assert r_toggle.status_code == 302
    assert "priority=High" in r_toggle.headers["Location"]
    assert "status=overdue" in r_toggle.headers["Location"]

    # Delete preserves filters and ignores invalid values safely.
    r_del = client.post(
        f"/assignments/{aid}/delete",
        data={
            "csrf_token": tok,
            "return_priority": "High",
            "return_status": "javascript:alert(1)",
            "return_sort": "DROP TABLE",
        },
        follow_redirects=False,
    )
    assert r_del.status_code == 302
    assert r_del.headers["Location"].endswith("/assignments?priority=High")


# ---------------------------------------------------------------------------
# Phase 4: SQL LIKE wildcard escaping
# ---------------------------------------------------------------------------

def test_escape_like_and_literal_search_in_subjects_and_assignments(client, db_path: Path):
    assert escape_like("100%") == "100\\%"
    assert escape_like("cs_1") == "cs\\_1"
    assert escape_like("a\\b") == "a\\\\b"

    _register_and_login(client)
    conn = open_connection(db_path)
    uid = conn.execute("SELECT id FROM users WHERE email = 'asha@university.edu';").fetchone()["id"]
    s1 = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color) VALUES (?, ?, ?, ?);",
        (uid, "Score 100% Bonus", "cs_1", "#8B5CF6"),
    ).lastrowid
    conn.execute(
        "INSERT INTO subjects (user_id, name, code, color) VALUES (?, ?, ?, ?);",
        (uid, "Score 1000 Extra", "csX1", "#3B82F6"),
    )
    conn.execute(
        "INSERT INTO subjects (user_id, name, code, color) VALUES (?, ?, ?, ?);",
        (uid, "Path C:\\Lab", "WIN1", "#06B6D4"),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at) VALUES (?, ?, ?, ?);",
        (uid, s1, "Achieve 100% coverage", "2027-01-10T23:59"),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at) VALUES (?, ?, ?, ?);",
        (uid, s1, "Achieve 1000 points", "2027-01-10T23:59"),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at) VALUES (?, ?, ?, ?);",
        (uid, s1, "Quiz cs_1 notes", "2027-01-10T23:59"),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at) VALUES (?, ?, ?, ?);",
        (uid, s1, "Quiz csX1 notes", "2027-01-10T23:59"),
    )
    conn.commit()
    conn.close()

    # Subjects literal wildcard searches
    sub_pct = client.get("/subjects?q=100%25").get_data(as_text=True)
    assert "Score 100% Bonus" in sub_pct
    assert "Score 1000 Extra" not in sub_pct

    sub_und = client.get("/subjects?q=cs_1").get_data(as_text=True)
    assert "cs_1" in sub_und
    assert "csX1" not in sub_und

    sub_bs = client.get("/subjects?q=C%3A%5CLab").get_data(as_text=True)
    assert "Path C:\\Lab" in sub_bs
    assert "Score 1000 Extra" not in sub_bs

    # Assignments literal wildcard searches
    asgn_pct = client.get("/assignments?q=100%25").get_data(as_text=True)
    assert "Achieve 100% coverage" in asgn_pct
    assert "Achieve 1000 points" not in asgn_pct

    asgn_und = client.get("/assignments?q=cs_1").get_data(as_text=True)
    assert "Quiz cs_1 notes" in asgn_und
    assert "Quiz csX1 notes" not in asgn_und

    # Ordinary partial matching still works case-insensitively.
    asgn_norm = client.get("/assignments?q=achieve").get_data(as_text=True)
    assert "Achieve 100% coverage" in asgn_norm
    assert "Achieve 1000 points" in asgn_norm


# ---------------------------------------------------------------------------
# Phase 5: Defensive analytics datetime handling
# ---------------------------------------------------------------------------

def test_analytics_handles_missing_and_invalid_datetimes_safely(app, db_path: Path):
    today = datetime(2026, 12, 30, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")).date()
    assert _exam_countdown_label(None, today) == (None, "")
    assert _exam_countdown_label("not-a-date", today) == (None, "")
    assert _exam_countdown_label("2026-12-30T15:00", today) == (0, "Today")

    conn = open_connection(db_path)
    uid = conn.execute(
        "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?);",
        ("Def User", "def@u.edu", "x"),
    ).lastrowid
    sid = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color, weekly_target_hours) VALUES (?, ?, ?, ?, ?);",
        (uid, "Bio", "BI101", "#166534", 3.0),
    ).lastrowid
    # Insert a valid upcoming assignment and a valid session alongside an invalid-length-valid malformed string.
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at, status) VALUES (?, ?, ?, ?, ?);",
        (uid, sid, "Bad Due", "9999-99-99T99:99", "Not started"),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at, status) VALUES (?, ?, ?, ?, ?);",
        (uid, sid, "Valid Due", "2026-12-31T23:59", "Not started"),
    )
    conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at) VALUES (?, ?, ?, ?);",
        (uid, sid, "Bad Exam", "9999-99-99T99:99"),
    )
    conn.commit()

    fixed_now = datetime(2026, 12, 30, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    dash = get_dashboard_data(conn, uid, now=fixed_now)
    prog = get_progress_data(conn, uid, now=fixed_now)
    conn.close()

    assert len(dash["upcoming_deadlines"]) == 2
    bad_item = next(a for a in dash["upcoming_deadlines"] if a["title"] == "Bad Due")
    assert bad_item["days_until"] is None
    assert prog["study_hours"] == 0.0


# ---------------------------------------------------------------------------
# Phase 6: Focus Mode idempotent retry protection
# ---------------------------------------------------------------------------

def test_focus_complete_retry_is_idempotent_without_duplicates(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/focus")
    payload = {
        "mode": "focus",
        "duration_minutes": 25,
        "notes": "Retry safety check",
        "started_at": "2026-12-29T10:00:00.123Z",
    }

    r1 = client.post(
        "/focus/complete",
        json=payload,
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert r1.status_code == 201
    id1 = r1.get_json()["id"]

    # Retry with the exact same started_at must return 200 duplicate=True and NOT insert another row.
    r2 = client.post(
        "/focus/complete",
        json=payload,
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert r2.status_code == 200
    assert r2.get_json()["duplicate"] is True
    assert r2.get_json()["id"] == id1

    # Different started_at saves as a new session (201).
    r3 = client.post(
        "/focus/complete",
        json={**payload, "started_at": "2026-12-29T10:30:00.456Z"},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert r3.status_code == 201
    assert r3.get_json()["id"] != id1

    conn = open_connection(db_path)
    total_rows = conn.execute("SELECT COUNT(*) FROM focus_sessions;").fetchone()[0]
    conn.close()
    assert total_rows == 2

    # Verify focus.js preserves pending_save until confirmed save.
    js = Path("app/static/js/focus.js").read_text(encoding="utf-8")
    assert '"pending_save"' in js
    assert '"Retry save"' in js
    assert "if (isSaving) return;" in js
    assert 'window.addEventListener("online"' in js


# ---------------------------------------------------------------------------
# Phase 7: Subjects delete flow, authorization & CSRF
# ---------------------------------------------------------------------------

def test_subject_delete_authorization_csrf_and_cascade(app, db_path: Path):
    c1 = app.test_client()
    c2 = app.test_client()
    _register_and_login(c1, name="Owner", email="owner@uni.edu")
    _register_and_login(c2, name="Other", email="other@uni.edu")

    tok1 = _csrf(c1, "/subjects")
    c1.post("/subjects", data={"csrf_token": tok1, "name": "Temp Course", "code": "TC101"})
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects WHERE name = 'Temp Course';").fetchone()["id"]
    uid = conn.execute("SELECT id FROM users WHERE email = 'owner@uni.edu';").fetchone()["id"]
    conn.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) VALUES (?, ?, ?, ?);",
        (uid, sid, "Keep this task", "2026-12-30"),
    )
    conn.commit()
    conn.close()

    # Cross-user delete rejected (404), missing CSRF rejected (400).
    tok2 = _csrf(c2, "/subjects")
    assert c2.post(f"/subjects/{sid}/delete", data={"csrf_token": tok2}).status_code == 404
    assert c1.post(f"/subjects/{sid}/delete", data={}).status_code == 400

    # Owner delete succeeds with success flash, removes subject, keeps task unlinked.
    res = c1.post(f"/subjects/{sid}/delete", data={"csrf_token": tok1}, follow_redirects=True)
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert 'Subject &#34;Temp Course&#34; deleted' in html or "Temp Course" in html
    assert "deleted along with its sessions" in html

    conn = open_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM subjects WHERE id = ?;", (sid,)).fetchone()[0] == 0
    task = conn.execute("SELECT title, subject_id FROM tasks;").fetchone()
    conn.close()
    assert task["title"] == "Keep this task"
    assert task["subject_id"] is None
