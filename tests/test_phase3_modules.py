"""Automated tests for Phase 3: Core Academic Modules & Cross-User Isolation."""

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import create_app
from app.db import open_connection


def _csrf(client, path="/dashboard") -> str:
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
    return tmp_path / "test_phase3.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def test_all_module_routes_require_login(client):
    for path in ("/subjects", "/planner", "/assignments", "/exams", "/tasks", "/profile"):
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 302
        assert "/login" in res.headers["Location"]


def test_subjects_crud_search_duplicate_and_cascade(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/subjects")

    # Create
    res = client.post(
        "/subjects",
        data={
            "csrf_token": tok,
            "name": "Database Systems",
            "code": "CS-304",
            "color": "#4338CA",
            "weekly_target_hours": "4.5",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert "Database Systems" in res.get_data(as_text=True)

    # Duplicate rejected (case-insensitive)
    dup = client.post(
        "/subjects",
        data={"csrf_token": tok, "name": "database systems", "weekly_target_hours": "2"},
        follow_redirects=True,
    )
    assert "already exists" in dup.get_data(as_text=True)

    conn = open_connection(db_path)
    sub_id = conn.execute("SELECT id FROM subjects WHERE name = 'Database Systems';").fetchone()["id"]
    uid = conn.execute("SELECT id FROM users WHERE email = 'asha@university.edu';").fetchone()["id"]
    conn.execute(
        "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at) "
        "VALUES (?, ?, 'SQL Joins', '2026-12-28T09:00', '2026-12-28T10:30');",
        (uid, sub_id),
    )
    conn.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) "
        "VALUES (?, ?, 'Bring textbook', '2026-12-28');",
        (uid, sub_id),
    )
    conn.commit()
    conn.close()

    # Search
    hit = client.get("/subjects?q=CS-304")
    assert "Database Systems" in hit.get_data(as_text=True)
    miss = client.get("/subjects?q=NOPE")
    assert "No matching subjects" in miss.get_data(as_text=True)

    # Edit
    client.post(
        f"/subjects/{sub_id}/edit",
        data={
            "csrf_token": tok,
            "name": "DBMS Lab",
            "code": "CS-304L",
            "color": "#0F766E",
            "weekly_target_hours": "6",
        },
        follow_redirects=True,
    )
    assert "DBMS Lab" in client.get("/subjects").get_data(as_text=True)

    # Delete cascades sessions but KEEPS task with subject_id NULL (TC-07)
    client.post(f"/subjects/{sub_id}/delete", data={"csrf_token": tok}, follow_redirects=True)
    conn = open_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM study_sessions;").fetchone()[0] == 0
    task = conn.execute("SELECT title, subject_id FROM tasks;").fetchone()
    conn.close()
    assert task["title"] == "Bring textbook"
    assert task["subject_id"] is None


def test_planner_crud_overlap_warning_and_invalid_time(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/subjects")
    client.post(
        "/subjects",
        data={"csrf_token": tok, "name": "Operating Systems", "code": "CS-302"},
    )
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects;").fetchone()["id"]
    conn.close()

    today = datetime.now().strftime("%Y-%m-%d")

    # End time before start time rejected (TC-04)
    bad = client.post(
        "/planner/sessions",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "topic": "Bad",
            "session_date": today,
            "start_time": "16:00",
            "end_time": "15:00",
            "return_view": "day",
            "return_date": today,
        },
        follow_redirects=True,
    )
    assert "End time must be after start time." in bad.get_data(as_text=True)

    # Valid session
    ok = client.post(
        "/planner/sessions",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "topic": "Deadlocks",
            "session_date": today,
            "start_time": "14:00",
            "end_time": "15:30",
            "return_view": "day",
            "return_date": today,
        },
        follow_redirects=True,
    )
    assert "Deadlocks" in ok.get_data(as_text=True)

    # Overlapping session saves WITH warning (FR-13 [A])
    overlap = client.post(
        "/planner/sessions",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "topic": "Paging",
            "session_date": today,
            "start_time": "15:00",
            "end_time": "16:30",
            "return_view": "week",
            "return_date": today,
        },
        follow_redirects=True,
    )
    html = overlap.get_data(as_text=True)
    assert "overlaps with" in html
    assert "Paging" in html

    # Toggle completion
    conn = open_connection(db_path)
    sess_id = conn.execute("SELECT id FROM study_sessions WHERE topic = 'Deadlocks';").fetchone()["id"]
    conn.close()
    client.post(
        f"/planner/sessions/{sess_id}/toggle",
        data={"csrf_token": tok, "return_view": "day", "return_date": today},
    )
    conn = open_connection(db_path)
    assert conn.execute("SELECT status FROM study_sessions WHERE id = ?;", (sess_id,)).fetchone()["status"] == "Completed"
    conn.close()

    # Delete session
    client.post(
        f"/planner/sessions/{sess_id}/delete",
        data={"csrf_token": tok, "return_view": "day", "return_date": today},
    )
    conn = open_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM study_sessions WHERE id = ?;", (sess_id,)).fetchone()[0] == 0
    conn.close()


def test_assignments_crud_filters_sql_safety_and_overdue(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/subjects")
    client.post("/subjects", data={"csrf_token": tok, "name": "Networks", "code": "CS-305"})
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects;").fetchone()["id"]
    conn.close()

    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")

    # Empty title rejected (TC-03)
    bad = client.post(
        "/assignments",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "   ",
            "due_date": tomorrow,
            "priority": "High",
        },
        follow_redirects=True,
    )
    assert "Assignment title is required." in bad.get_data(as_text=True)

    # Create overdue + upcoming assignment
    client.post(
        "/assignments",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "TCP Lab",
            "description": "Congestion control",
            "due_date": yesterday,
            "due_time": "23:59",
            "priority": "High",
        },
        follow_redirects=True,
    )
    client.post(
        "/assignments",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "Socket Quiz",
            "due_date": tomorrow,
            "due_time": "23:59",
            "priority": "Low",
        },
        follow_redirects=True,
    )

    # Filter overdue
    overdue_html = client.get("/assignments?status=overdue").get_data(as_text=True)
    assert "TCP Lab" in overdue_html
    assert "Socket Quiz" not in overdue_html

    # SQL-injection-like search treated as plain text (TC-12)
    sqli_html = client.get("/assignments?q=' OR 1=1 --").get_data(as_text=True)
    assert "No matching assignments" in sqli_html

    # Mark TCP Lab completed -> sets completed_at and clears overdue
    conn = open_connection(db_path)
    aid = conn.execute("SELECT id FROM assignments WHERE title = 'TCP Lab';").fetchone()["id"]
    conn.close()
    client.post(
        f"/assignments/{aid}/status",
        data={"csrf_token": tok, "status": "Completed"},
    )
    conn = open_connection(db_path)
    row = conn.execute("SELECT status, completed_at FROM assignments WHERE id = ?;", (aid,)).fetchone()
    conn.close()
    assert row["status"] == "Completed"
    assert row["completed_at"] is not None

    assert "No matching assignments" in client.get("/assignments?status=overdue").get_data(as_text=True)

    # Sort by title
    sorted_html = client.get("/assignments?sort=title").get_data(as_text=True)
    assert sorted_html.index("Socket Quiz") < sorted_html.index("TCP Lab")

    # Edit & delete
    client.post(
        f"/assignments/{aid}/edit",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "TCP Lab Revised",
            "due_date": tomorrow,
            "due_time": "18:00",
            "priority": "Medium",
            "status": "In progress",
        },
    )
    conn = open_connection(db_path)
    edited = conn.execute("SELECT title, status, completed_at FROM assignments WHERE id = ?;", (aid,)).fetchone()
    conn.close()
    assert edited["title"] == "TCP Lab Revised"
    assert edited["completed_at"] is None

    client.post(f"/assignments/{aid}/delete", data={"csrf_token": tok})
    conn = open_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM assignments WHERE id = ?;", (aid,)).fetchone()[0] == 0
    conn.close()


def test_exams_crud_and_upcoming_past_scopes(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/subjects")
    client.post("/subjects", data={"csrf_token": tok, "name": "Math", "code": "MA-101"})
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects;").fetchone()["id"]
    conn.close()

    future = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
    past = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")

    client.post(
        "/exams",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "Calculus Final",
            "exam_date": future,
            "exam_time": "09:30",
            "venue": "Hall B-12",
            "syllabus_notes": "Limits, Integrals, Series",
        },
        follow_redirects=True,
    )
    client.post(
        "/exams",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "Old Quiz",
            "exam_date": past,
            "exam_time": "09:30",
        },
        follow_redirects=True,
    )

    upcoming_html = client.get("/exams?scope=upcoming").get_data(as_text=True)
    assert "Calculus Final" in upcoming_html
    assert "5 days left" in upcoming_html
    assert "Limits, Integrals, Series" in upcoming_html
    assert "Old Quiz" not in upcoming_html

    past_html = client.get("/exams?scope=past").get_data(as_text=True)
    assert "Old Quiz" in past_html
    assert "Calculus Final" not in past_html


def test_daily_tasks_crud_and_toggle(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/tasks")
    today = datetime.now().strftime("%Y-%m-%d")

    client.post(
        "/tasks",
        data={"csrf_token": tok, "title": "Print lab manual", "task_date": today, "subject_id": ""},
        follow_redirects=True,
    )
    conn = open_connection(db_path)
    tid = conn.execute("SELECT id FROM tasks;").fetchone()["id"]
    conn.close()

    html = client.get(f"/tasks?date={today}").get_data(as_text=True)
    assert "0 / 1 done" in html

    client.post(f"/tasks/{tid}/toggle", data={"csrf_token": tok, "return_date": today})
    html = client.get(f"/tasks?date={today}").get_data(as_text=True)
    assert "1 / 1 done" in html

    client.post(f"/tasks/{tid}/delete", data={"csrf_token": tok, "return_date": today})
    conn = open_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM tasks;").fetchone()[0] == 0
    conn.close()


def test_profile_update_email_verification_and_password_change(client):
    _register_and_login(client, name="Asha Patel", email="asha@university.edu", password="Password1")
    tok = _csrf(client, "/profile")

    # Name + academic label update without password change works
    ok = client.post(
        "/profile/details",
        data={
            "csrf_token": tok,
            "full_name": "Asha Sharma",
            "academic_label": "Final Year · CS",
            "email": "asha@university.edu",
        },
        follow_redirects=True,
    )
    assert "Asha Sharma" in ok.get_data(as_text=True)
    assert "Final Year · CS" in ok.get_data(as_text=True)

    # Changing email without current password is rejected
    bad_email = client.post(
        "/profile/details",
        data={
            "csrf_token": tok,
            "full_name": "Asha Sharma",
            "email": "asha.new@university.edu",
            "current_password": "",
        },
    )
    assert bad_email.status_code == 400
    assert "Enter your current password to change your email." in bad_email.get_data(as_text=True)

    # Changing password works and allows login with new password
    pw_ok = client.post(
        "/profile/password",
        data={
            "csrf_token": tok,
            "current_password": "Password1",
            "new_password": "NewPassword2",
            "confirm_password": "NewPassword2",
        },
        follow_redirects=True,
    )
    assert "Password updated successfully." in pw_ok.get_data(as_text=True)

    client.post("/logout", data={"csrf_token": _csrf(client, "/profile")})
    tok = _csrf(client, "/login")
    login_new = client.post(
        "/login",
        data={"csrf_token": tok, "email": "asha@university.edu", "password": "NewPassword2"},
        follow_redirects=False,
    )
    assert login_new.status_code == 302
    assert login_new.headers["Location"].endswith("/dashboard")


def test_cross_user_isolation_across_all_modules(app, db_path: Path):
    client_a = app.test_client()
    client_b = app.test_client()

    _register_and_login(client_a, name="Alice", email="alice@u.edu", password="Password1")
    tok_a = _csrf(client_a, "/subjects")
    today = datetime.now().strftime("%Y-%m-%d")

    client_a.post("/subjects", data={"csrf_token": tok_a, "name": "Alice Secret", "code": "SEC-1"})
    conn = open_connection(db_path)
    sub_a = conn.execute("SELECT id FROM subjects WHERE name = 'Alice Secret';").fetchone()["id"]
    conn.close()

    client_a.post(
        "/planner/sessions",
        data={"csrf_token": tok_a, "subject_id": str(sub_a), "topic": "Secret study", "session_date": today, "start_time": "10:00", "end_time": "11:00"},
    )
    client_a.post(
        "/assignments",
        data={"csrf_token": tok_a, "subject_id": str(sub_a), "title": "Secret hw", "due_date": today, "priority": "High"},
    )
    client_a.post(
        "/exams",
        data={"csrf_token": tok_a, "subject_id": str(sub_a), "title": "Secret exam", "exam_date": today, "exam_time": "14:00"},
    )
    client_a.post(
        "/tasks",
        data={"csrf_token": tok_a, "title": "Secret task", "task_date": today, "subject_id": str(sub_a)},
    )

    conn = open_connection(db_path)
    sess_a = conn.execute("SELECT id FROM study_sessions;").fetchone()["id"]
    asgn_a = conn.execute("SELECT id FROM assignments;").fetchone()["id"]
    exam_a = conn.execute("SELECT id FROM exams;").fetchone()["id"]
    task_a = conn.execute("SELECT id FROM tasks;").fetchone()["id"]
    conn.close()

    # Log in as Bob and try to view, reference, edit, and delete Alice's records (TC-10).
    _register_and_login(client_b, name="Bob", email="bob@u.edu", password="Password1")
    tok_b = _csrf(client_b, "/subjects")

    for url in ("/subjects", "/planner", "/assignments", "/exams", "/tasks"):
        html = client_b.get(url).get_data(as_text=True)
        assert "Secret" not in html

    assert client_b.post(f"/subjects/{sub_a}/edit", data={"csrf_token": tok_b, "name": "Hacked"}).status_code == 404
    assert client_b.post(f"/subjects/{sub_a}/delete", data={"csrf_token": tok_b}).status_code == 404
    assert client_b.post(f"/planner/sessions/{sess_a}/delete", data={"csrf_token": tok_b}).status_code == 404
    assert client_b.post(f"/planner/sessions/{sess_a}/toggle", data={"csrf_token": tok_b}).status_code == 404
    assert client_b.post(f"/assignments/{asgn_a}/delete", data={"csrf_token": tok_b}).status_code == 404
    assert client_b.post(f"/assignments/{asgn_a}/status", data={"csrf_token": tok_b, "status": "Completed"}).status_code == 404
    assert client_b.post(f"/exams/{exam_a}/delete", data={"csrf_token": tok_b}).status_code == 404
    assert client_b.post(f"/tasks/{task_a}/delete", data={"csrf_token": tok_b}).status_code == 404

    # Bob cannot attach his new assignment to Alice's subject_id either.
    client_b.post(
        "/assignments",
        data={"csrf_token": tok_b, "subject_id": str(sub_a), "title": "Spoofed", "due_date": today},
    )
    conn = open_connection(db_path)
    assert conn.execute("SELECT COUNT(*) FROM assignments WHERE title = 'Spoofed';").fetchone()[0] == 0
    conn.close()
