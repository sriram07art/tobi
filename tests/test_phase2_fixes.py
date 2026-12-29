"""Regression tests for Phase 2 final bug fixes (BUG-01 to BUG-13)."""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app import create_app
from app.db import open_connection
from app.routes.focus import _format_completed_time
from app.services.analytics import get_dashboard_data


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
    return tmp_path / "test_phase2_fixes.db"


@pytest.fixture
def app(db_path: Path):
    return create_app("testing", config_override={"DATABASE_PATH": str(db_path)})


@pytest.fixture
def client(app):
    return app.test_client()


def test_mobile_topbar_and_bottom_nav_accessibility_and_labels(client):
    """Covers BUG-01, BUG-02, and BUG-08."""
    _register_and_login(client)
    html = client.get("/planner").get_data(as_text=True)

    # BUG-01: responsive title wrapper class present on topbar.
    assert "sf-topbar-title" in html
    # BUG-02: Quick add dropdown button exposes an explicit accessible name even when label text is hidden on mobile.
    assert 'aria-label="Quick add"' in html
    # BUG-08: mobile bottom nav labels /assignments as "Assign." rather than misleading "Tasks".
    assert re.search(
        r'<a[^>]*href="/assignments"[^>]*class="sf-bottom-link[^"]*"[^>]*>.*?<span>Assign\.</span>',
        html,
        re.DOTALL,
    )


def test_focus_mode_storage_key_scoped_to_user_id(client, db_path: Path):
    """Covers BUG-04: #focus-app includes distinct data-user-id per student."""
    _register_and_login(client, name="User One", email="u1@university.edu")
    html1 = client.get("/focus").get_data(as_text=True)
    m1 = re.search(r'id="focus-app"[^>]*data-user-id="(\d+)"', html1)
    assert m1, "Missing data-user-id on #focus-app"

    tok = _csrf(client, "/dashboard")
    client.post("/logout", data={"csrf_token": tok})

    _register_and_login(client, name="User Two", email="u2@university.edu")
    html2 = client.get("/focus").get_data(as_text=True)
    m2 = re.search(r'id="focus-app"[^>]*data-user-id="(\d+)"', html2)
    assert m2, "Missing data-user-id on #focus-app for second user"
    assert m1.group(1) != m2.group(1)


def test_dashboard_eliminates_duplicate_subject_queries_and_inlines_json(client, db_path: Path, monkeypatch):
    """Covers BUG-07: fewer SQL SELECT queries and inline data-subject-breakdown JSON."""
    _register_and_login(client)
    conn = open_connection(db_path)
    uid = conn.execute("SELECT id FROM users WHERE email = ?;", ("asha@university.edu",)).fetchone()["id"]
    today_iso = datetime.now().date().isoformat()
    sid = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color, weekly_target_hours) VALUES (?, ?, ?, ?, ?);",
        (uid, "Algorithms & <Data>", "CS-201", "#3B82F6", 4.0),
    ).lastrowid
    conn.execute(
        "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at, status) "
        "VALUES (?, ?, ?, ?, ?, ?);",
        (uid, sid, "Graphs", f"{today_iso}T09:00", f"{today_iso}T10:30", "Completed"),
    )
    conn.commit()

    # Count SQL statements executed inside get_dashboard_data().
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        data = get_dashboard_data(conn, uid)
    finally:
        conn.set_trace_callback(None)
        conn.close()

    select_count = sum(1 for stmt in statements if stmt.lstrip().upper().startswith("SELECT"))
    assert select_count < 17, f"Expected fewer than 17 SELECT queries, got {select_count}"
    assert len(data["subject_breakdown"]) == 1
    assert data["subject_breakdown"][0]["name"] == "Algorithms & <Data>"
    assert data["subject_breakdown"][0]["logged_hours"] == 1.5

    # Verify /dashboard embeds escaped JSON directly inside data-subject-breakdown.
    dash_html = client.get("/dashboard").get_data(as_text=True)
    assert "Algorithms & <Data>" not in dash_html  # Raw angle brackets must never leak.
    match = re.search(r"data-subject-breakdown='([^']*)'", dash_html)
    assert match, "Missing data-subject-breakdown attribute on dashboard chart root"
    parsed = json.loads(match.group(1))
    assert parsed[0]["name"] == "Algorithms & <Data>"
    assert parsed[0]["logged_hours"] == 1.5


def test_focus_completed_time_formats_local_without_utc_suffix(client):
    """Covers BUG-09: UTC timestamp converts to APP_TIMEZONE (IST) HH:MM and UI drops 'UTC'."""
    from app.validators import get_app_tz

    utc_str = "2026-12-29T10:15:00Z"
    expected_ist = (
        datetime.strptime(utc_str[:19], "%Y-%m-%dT%H:%M:%S")
        .replace(tzinfo=timezone.utc)
        .astimezone(get_app_tz())
        .strftime("%H:%M")
    )
    assert _format_completed_time(utc_str) == expected_ist

    _register_and_login(client)
    tok = _csrf(client, "/focus")
    res = client.post(
        "/focus/complete",
        json={"mode": "focus", "duration_minutes": 25, "notes": "Done"},
        headers={"X-CSRFToken": tok, "Accept": "application/json"},
    )
    assert res.status_code == 201
    focus_html = client.get("/focus").get_data(as_text=True)
    assert " UTC" not in focus_html


def test_password_toggle_buttons_have_distinct_accessible_name(client):
    """Covers BUG-10: password toggles do not collide with input label 'Password'."""
    for path in ("/login", "/register"):
        html = client.get(path).get_data(as_text=True)
        assert 'aria-label="Show password"' not in html
        assert 'aria-label="Toggle password visibility"' in html

    _register_and_login(client)
    prof_html = client.get("/profile").get_data(as_text=True)
    assert 'aria-label="Show password"' not in prof_html
    assert prof_html.count('aria-label="Toggle password visibility"') == 2


def test_theme_cookie_sets_initial_html_data_theme(client):
    """Covers BUG-13: server renders data-theme from cookie to prevent light/dark reload flash."""
    default_html = client.get("/login").get_data(as_text=True)
    assert '<html lang="en" data-theme="light">' in default_html

    client.set_cookie("studyflow_theme", "dark")
    dark_html = client.get("/login").get_data(as_text=True)
    assert '<html lang="en" data-theme="dark">' in dark_html

    client.set_cookie("studyflow_theme", "light")
    light_html = client.get("/login").get_data(as_text=True)
    assert '<html lang="en" data-theme="light">' in light_html


def test_accessibility_landmarks_swatches_and_tablet_filters(client):
    """Covers final sweep fixes: nav/logo labels, color swatch labels, and tablet filter sizing."""
    _register_and_login(client)
    subjects_html = client.get("/subjects").get_data(as_text=True)
    assert 'aria-label="Main navigation"' in subjects_html
    assert 'aria-label="Mobile navigation"' in subjects_html
    assert 'aria-label="StudyFlow Dashboard"' in subjects_html

    # Every color swatch radio input must expose an accessible name.
    radios = re.findall(r'<input[^>]*type="radio"[^>]*name="color"[^>]*>', subjects_html)
    assert radios, "Expected subject color swatch radio inputs"
    for radio in radios:
        assert 'aria-label="' in radio, f"Missing aria-label on radio: {radio}"

    # Create a subject so the /assignments filter bar renders, then check md widths.
    tok = _csrf(client, "/subjects")
    client.post(
        "/subjects",
        data={"csrf_token": tok, "name": "Algorithms", "code": "CS201", "weekly_target_hours": "4", "color": "#8B5CF6"},
    )
    assign_html = client.get("/assignments").get_data(as_text=True)
    assert re.search(
        r'class="col-6 col-md-3 col-xl-2">\s*<label for="filter-priority"',
        assign_html,
    )
    assert re.search(
        r'class="col-6 col-md-3 col-xl-2">\s*<label for="filter-subject"',
        assign_html,
    )

