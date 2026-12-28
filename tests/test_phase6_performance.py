"""Automated performance, query-plan, and caching tests for Phase 6."""

import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from werkzeug.security import generate_password_hash

from app import create_app
from app.db import open_connection


@pytest.fixture
def seeded_app(tmp_path: Path):
    db_path = tmp_path / "perf.db"
    application = create_app("testing", config_override={"DATABASE_PATH": str(db_path)})
    conn = open_connection(db_path)

    pw = generate_password_hash("Password1")
    uid = conn.execute(
        "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?);",
        ("Perf User", "perf@u.edu", pw),
    ).lastrowid

    sids = []
    for i in range(6):
        sids.append(
            conn.execute(
                "INSERT INTO subjects (user_id, name, code, color, weekly_target_hours) "
                "VALUES (?, ?, ?, ?, ?);",
                (uid, f"Subject {i}", f"CS-10{i}", "#4338CA", 4.0),
            ).lastrowid
        )

    today = datetime.now().date()
    for i in range(200):
        d = (today - timedelta(days=i % 40) + timedelta(days=i % 10)).isoformat()
        conn.execute(
            "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at, status) "
            "VALUES (?, ?, ?, ?, ?, ?);",
            (uid, sids[i % 6], f"Topic {i}", f"{d}T09:00", f"{d}T10:30", "Completed" if i % 2 == 0 else "Planned"),
        )
    for i in range(150):
        d = (today - timedelta(days=10) + timedelta(days=i % 30)).isoformat()
        conn.execute(
            "INSERT INTO assignments (user_id, subject_id, title, due_at, priority, status) "
            "VALUES (?, ?, ?, ?, ?, ?);",
            (uid, sids[i % 6], f"Assignment {i}", f"{d}T23:59", ("Low", "Medium", "High")[i % 3], ("Not started", "In progress", "Completed")[i % 3]),
        )
    for i in range(30):
        d = (today - timedelta(days=5) + timedelta(days=i * 2)).isoformat()
        conn.execute(
            "INSERT INTO exams (user_id, subject_id, title, exam_at, venue) VALUES (?, ?, ?, ?, ?);",
            (uid, sids[i % 6], f"Exam {i}", f"{d}T09:30", f"Hall {i}"),
        )
    for i in range(150):
        d = (today - timedelta(days=5) + timedelta(days=i % 15)).isoformat()
        conn.execute(
            "INSERT INTO tasks (user_id, subject_id, title, task_date, is_completed) VALUES (?, ?, ?, ?, ?);",
            (uid, sids[i % 6] if i % 5 else None, f"Task {i}", d, i % 2),
        )
    conn.commit()
    conn.close()
    return application, db_path, uid


def test_static_assets_carry_cache_control(seeded_app):
    app, _, _ = seeded_app
    client = app.test_client()
    css = client.get("/static/css/style.css")
    js = client.get("/static/js/app.js")
    assert css.status_code == 200
    assert js.status_code == 200
    assert "max-age=604800" in css.headers.get("Cache-Control", "")
    assert "max-age=604800" in js.headers.get("Cache-Control", "")


def test_core_queries_use_indexes_not_full_table_scans(seeded_app):
    _, db_path, uid = seeded_app
    conn = open_connection(db_path)
    try:
        queries = [
            (
                "SELECT id FROM study_sessions WHERE user_id = ? AND start_at >= ? AND start_at <= ?;",
                (uid, "2026-12-28T00:00", "2026-12-28T23:59"),
            ),
            (
                "SELECT id FROM assignments WHERE user_id = ? AND status != 'Completed' AND due_at < ?;",
                (uid, "2026-12-28T08:00"),
            ),
            (
                "SELECT id FROM exams WHERE user_id = ? AND exam_at >= ?;",
                (uid, "2026-12-28T08:00"),
            ),
            (
                "SELECT id FROM tasks WHERE user_id = ? AND task_date = ?;",
                (uid, "2026-12-28"),
            ),
        ]
        for sql, params in queries:
            plan = " ".join(
                row[3] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
            )
            assert "SCAN " not in plan, f"Unexpected full table scan: {plan}"
            assert "USING INDEX" in plan or "USING COVERING INDEX" in plan, f"No index used: {plan}"
    finally:
        conn.close()


def test_all_pages_render_fast_with_530_records(seeded_app):
    app, _, _ = seeded_app
    client = app.test_client()
    tok = re.search(r'name="csrf_token"\s+value="([^"]+)"', client.get("/login").get_data(as_text=True)).group(1)
    client.post("/login", data={"csrf_token": tok, "email": "perf@u.edu", "password": "Password1"})

    for url in ("/dashboard", "/subjects", "/planner", "/assignments", "/exams", "/tasks", "/progress", "/progress/data", "/profile"):
        t0 = time.perf_counter()
        res = client.get(url)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert res.status_code == 200, f"{url} returned {res.status_code}"
        assert elapsed_ms < 500, f"{url} took {elapsed_ms:.1f} ms (exceeded 500 ms budget)"
