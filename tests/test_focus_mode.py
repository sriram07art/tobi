"""Automated tests for Focus Mode (/focus) — Timer Persistence, Stats, Security & Cascades."""

import re
from pathlib import Path

import pytest

from app import create_app
from app.db import open_connection
from app.routes.focus import format_duration_minutes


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
    return tmp_path / "test_focus.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def test_format_duration_minutes():
    assert format_duration_minutes(0) == "0 min"
    assert format_duration_minutes(25) == "25 min"
    assert format_duration_minutes(60) == "1h"
    assert format_duration_minutes(75) == "1h 15m"


def test_focus_routes_require_login(client):
    assert client.get("/focus").status_code == 302
    res_json = client.get("/focus/data", headers={"Accept": "application/json"})
    assert res_json.status_code == 401
    assert client.post("/focus/complete").status_code == 400  # CSRF checked before view


def test_focus_page_empty_state_and_modes(client):
    _register_and_login(client)
    res = client.get("/focus")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "Focus Mode" in html
    assert "25:00" in html
    assert "Short break" in html
    assert "Long break" in html
    assert "0 min" in html
    assert "No sessions recorded yet" in html
    assert "data-theme-toggle" in html


def test_complete_focus_and_break_sessions_persist_and_aggregate(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/subjects")
    client.post(
        "/subjects",
        data={"csrf_token": tok, "name": "Python Programming", "code": "CS302", "weekly_target_hours": "5"},
    )
    conn = open_connection(db_path)
    sid = conn.execute("SELECT id FROM subjects WHERE name = 'Python Programming';").fetchone()["id"]
    conn.close()

    focus_tok = _csrf(client, "/focus")

    # 1. Save a 25-minute focus session linked to Python Programming
    r1 = client.post(
        "/focus/complete",
        json={
            "mode": "focus",
            "duration_minutes": 25,
            "subject_id": sid,
            "notes": "Decorators & generators",
        },
        headers={"X-CSRFToken": focus_tok, "Accept": "application/json"},
    )
    assert r1.status_code == 201
    d1 = r1.get_json()
    assert d1["session"]["subject_name"] == "Python Programming"
    assert d1["session"]["duration_minutes"] == 25
    assert d1["today_stats"]["focus_minutes"] == 25
    assert d1["today_stats"]["focus_sessions"] == 1
    assert d1["today_stats"]["break_sessions"] == 0

    # 2. Save a 5-minute short break (no subject)
    r2 = client.post(
        "/focus/complete",
        json={"mode": "short_break", "duration_minutes": 5},
        headers={"X-CSRFToken": focus_tok, "Accept": "application/json"},
    )
    assert r2.status_code == 201
    assert r2.get_json()["today_stats"]["break_sessions"] == 1
    assert r2.get_json()["today_stats"]["focus_minutes"] == 25

    # 3. Save a 15-minute long break and another 25-min + 25-min focus = 75 min ("1h 15m")
    client.post(
        "/focus/complete",
        json={"mode": "long_break", "duration_minutes": 15},
        headers={"X-CSRFToken": focus_tok, "Accept": "application/json"},
    )
    client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25},
        headers={"X-CSRFToken": focus_tok, "Accept": "application/json"},
    )
    r_last = client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25},
        headers={"X-CSRFToken": focus_tok, "Accept": "application/json"},
    )
    assert r_last.status_code == 201
    stats = r_last.get_json()["today_stats"]
    assert stats["focus_minutes"] == 75
    assert stats["focus_time_label"] == "1h 15m"
    assert stats["focus_sessions"] == 3
    assert stats["break_sessions"] == 2

    # Verify rendered /focus page reflects SQLite totals after reload
    html = client.get("/focus").get_data(as_text=True)
    assert "1h 15m" in html
    assert "Decorators &amp; generators" in html
    assert "Python Programming" in html

    # Verify deleting the subject keeps focus history with General study
    client.post(f"/subjects/{sid}/delete", data={"csrf_token": focus_tok})
    data_res = client.get("/focus/data", headers={"Accept": "application/json"})
    assert data_res.status_code == 200
    history = data_res.get_json()["history"]
    assert len(history) == 5
    py_session = next(item for item in history if item["notes"] == "Decorators & generators")
    assert py_session["subject_id"] is None
    assert py_session["subject_name"] == "General study"


def test_focus_validation_xss_and_csrf(client):
    _register_and_login(client)
    tok = _csrf(client, "/focus")

    # Missing CSRF rejected
    assert client.post("/focus/complete", json={"mode": "focus", "duration_minutes": 25}).status_code == 400

    # Invalid mode
    bad_mode = client.post(
        "/focus/complete",
        json={"mode": "nap", "duration_minutes": 25},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert bad_mode.status_code == 400

    # Out-of-range duration
    bad_dur = client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 0},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert bad_dur.status_code == 400

    # Notes > 200 chars rejected
    bad_notes = client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25, "notes": "x" * 201},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert bad_notes.status_code == 400

    # XSS payload escaped on /focus
    xss = "<script>alert('focus-xss')</script>"
    ok = client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25, "notes": xss},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert ok.status_code == 201
    html = client.get("/focus").get_data(as_text=True)
    assert xss not in html
    assert "&lt;script&gt;" in html


def test_focus_cross_user_isolation_and_delete(app, db_path: Path):
    c1 = app.test_client()
    c2 = app.test_client()

    _register_and_login(c1, name="User One", email="u1@uni.edu", password="Password1")
    _register_and_login(c2, name="User Two", email="u2@uni.edu", password="Password1")

    tok1 = _csrf(c1, "/subjects")
    c1.post("/subjects", data={"csrf_token": tok1, "name": "Secret Subject", "code": "SEC1"})
    conn = open_connection(db_path)
    sid1 = conn.execute("SELECT id FROM subjects WHERE name = 'Secret Subject';").fetchone()["id"]
    conn.close()

    # User 1 saves a focus session
    r1 = c1.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25, "subject_id": sid1, "notes": "Private focus"},
        headers={"X-CSRFToken": _csrf(c1, "/focus"), "Accept": "application/json"},
    )
    assert r1.status_code == 201
    fs_id = r1.get_json()["id"]

    # User 2 cannot attach User 1's subject
    tok2 = _csrf(c2, "/focus")
    spoof = c2.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25, "subject_id": sid1},
        headers={"X-CSRFToken": tok2, "Accept": "application/json"},
    )
    assert spoof.status_code == 400

    # User 2 cannot see User 1's history
    data2 = c2.get("/focus/data", headers={"Accept": "application/json"}).get_json()
    assert data2["history"] == []
    assert data2["today_stats"]["focus_minutes"] == 0

    # User 2 cannot delete User 1's session (returns 404)
    del_spoof = c2.post(f"/focus/{fs_id}/delete", data={"csrf_token": tok2})
    assert del_spoof.status_code == 404

    # User 1 can delete their own session
    del_own = c1.post(f"/focus/{fs_id}/delete", data={"csrf_token": _csrf(c1, "/focus")}, follow_redirects=True)
    assert del_own.status_code == 200
    assert "Focus session deleted." in del_own.get_data(as_text=True)

    data1 = c1.get("/focus/data", headers={"Accept": "application/json"}).get_json()
    assert data1["history"] == []
    assert data1["today_stats"]["focus_minutes"] == 0


def test_focus_date_filter_and_delete_user_cascade(client, db_path: Path):
    _register_and_login(client)
    tok = _csrf(client, "/focus")

    r_old = client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25, "completed_date": "2026-12-20", "notes": "Earlier session"},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert r_old.status_code == 201

    # Today should remain 0 min
    today_stats = client.get("/focus/data", headers={"Accept": "application/json"}).get_json()["today_stats"]
    assert today_stats["focus_minutes"] == 0

    # Filtering by 2026-12-20 shows the saved session
    old_data = client.get("/focus/data?date=2026-12-20", headers={"Accept": "application/json"}).get_json()
    assert old_data["day_stats"]["focus_minutes"] == 25
    assert old_data["history"][0]["notes"] == "Earlier session"

    # Deleting user cascades focus_sessions
    conn = open_connection(db_path)
    conn.execute("DELETE FROM users;")
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM focus_sessions;").fetchone()[0] == 0
    conn.close()
