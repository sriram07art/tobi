"""Automated integration tests for Phase 4: Dashboard, Reminders & Progress."""

import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import create_app
from app.db import open_connection
from app.services.analytics import session_duration_hours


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
    return tmp_path / "test_phase4.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def test_session_duration_hours_edge_cases():
    assert session_duration_hours("2026-12-28T09:00", "2026-12-28T10:30") == 1.5
    assert session_duration_hours("2026-12-28T09:00", "2026-12-28T09:00") == 0.0
    assert session_duration_hours("2026-12-28T11:00", "2026-12-28T10:00") == 0.0


def test_empty_state_dashboard_and_progress_have_no_fake_data(client):
    _register_and_login(client)

    dash = client.get("/dashboard")
    assert dash.status_code == 200
    dash_html = dash.get_data(as_text=True)
    assert "Nothing planned today" in dash_html
    assert "No overdue assignments" in dash_html
    assert "No upcoming exams scheduled." in dash_html
    assert "0 of 0 weekly items completed" in dash_html
    assert "0.0 h" in dash_html
    assert "0%" in dash_html
    # Confirm no Stitch placeholder names leaked into templates.
    assert "Ravi Sharma" not in dash_html
    assert "CS-304" not in dash_html

    prog = client.get("/progress")
    assert prog.status_code == 200
    prog_html = prog.get_data(as_text=True)
    assert "0.0 h" in prog_html
    assert "0%" in prog_html
    assert "No subjects yet." in prog_html

    data_res = client.get("/progress/data", headers={"Accept": "application/json"})
    assert data_res.status_code == 200
    payload = data_res.get_json()
    assert payload["study_hours"] == 0.0
    assert payload["completion_rate"] == 0
    assert len(payload["daily_hours"]) == 7
    assert len(payload["weekly_trend"]) == 4
    assert payload["subject_breakdown"] == []


def test_progress_data_requires_authentication(client):
    res_json = client.get("/progress/data", headers={"Accept": "application/json"})
    assert res_json.status_code == 401
    res_html = client.get("/progress", follow_redirects=False)
    assert res_html.status_code == 302


def test_integration_tc05_and_tc06_dashboard_reminders_and_hours(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/subjects")
    client.post(
        "/subjects",
        data={
            "csrf_token": tok,
            "name": "Database Systems",
            "code": "CS-304",
            "color": "#4338CA",
            "weekly_target_hours": "4.5",
        },
    )
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects;").fetchone()["id"]
    conn.close()

    today = datetime.now().strftime("%Y-%m-%d")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    exam_day = (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")

    # TC-05: assignment due tomorrow appears on dashboard & reminders
    client.post(
        "/assignments",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "ER Model Draft",
            "due_date": tomorrow,
            "due_time": "23:59",
            "priority": "High",
        },
    )
    # Overdue assignment
    client.post(
        "/assignments",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "Missed Quiz",
            "due_date": yesterday,
            "due_time": "23:59",
            "priority": "High",
        },
    )
    # Exam within 7 days
    client.post(
        "/exams",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "title": "DBMS Mid-Term",
            "exam_date": exam_day,
            "exam_time": "09:30",
            "venue": "Hall B-12",
        },
    )
    # TC-06: 90-minute session planned today, then marked Completed
    client.post(
        "/planner/sessions",
        data={
            "csrf_token": tok,
            "subject_id": str(sid),
            "topic": "Normalization",
            "session_date": today,
            "start_time": "09:00",
            "end_time": "10:30",
        },
    )
    conn = open_connection(db_path)
    sess_id = conn.execute("SELECT id FROM study_sessions;").fetchone()["id"]
    conn.close()

    # Before completing session: study hours = 0.0
    before = client.get("/progress/data").get_json()
    assert before["study_hours"] == 0.0

    # Complete session from dashboard toggle
    client.post(
        f"/planner/sessions/{sess_id}/toggle",
        data={"csrf_token": tok, "next": "dashboard"},
    )

    after = client.get("/progress/data").get_json()
    assert after["study_hours"] == 1.5

    dash_html = client.get("/dashboard").get_data(as_text=True)
    assert "ER Model Draft" in dash_html
    assert "Due tomorrow" in dash_html
    assert "Missed Quiz" in dash_html
    assert "DBMS Mid-Term" in dash_html
    assert "Hall B-12" in dash_html
    assert "1.5 h" in dash_html
    assert "Normalization" in dash_html


def test_progress_subject_filter_blocks_cross_user_subject(app, db_path: Path):
    client_a = app.test_client()
    client_b = app.test_client()

    _register_and_login(client_a, name="Alice", email="alice@u.edu", password="Password1")
    tok_a = _csrf(client_a, "/subjects")
    today = datetime.now().strftime("%Y-%m-%d")
    client_a.post("/subjects", data={"csrf_token": tok_a, "name": "Alice Math", "weekly_target_hours": "3"})
    conn = open_connection(db_path)
    sub_a = conn.execute("SELECT id FROM subjects WHERE name = 'Alice Math';").fetchone()["id"]
    conn.close()
    client_a.post(
        "/planner/sessions",
        data={
            "csrf_token": tok_a,
            "subject_id": str(sub_a),
            "topic": "Private study",
            "session_date": today,
            "start_time": "08:00",
            "end_time": "10:00",
            "status": "Completed",
        },
    )
    conn = open_connection(db_path)
    sess_a = conn.execute("SELECT id FROM study_sessions;").fetchone()["id"]
    conn.close()
    client_a.post(f"/planner/sessions/{sess_a}/toggle", data={"csrf_token": tok_a})

    _register_and_login(client_b, name="Bob", email="bob@u.edu", password="Password1")
    payload = client_b.get(f"/progress/data?subject_id={sub_a}").get_json()
    assert payload["study_hours"] == 0.0
    assert payload["completed_items"] == 0
    assert "Alice Math" not in client_b.get(f"/progress?subject_id={sub_a}").get_data(as_text=True)
