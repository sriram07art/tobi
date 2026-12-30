"""Automated verification tests for Phase 1: Architecture & Database."""

import sqlite3
from pathlib import Path

import pytest

from app import create_app
from app.db import init_schema, open_connection, verify_foreign_keys


@pytest.fixture
def temp_db_path(tmp_path: Path) -> Path:
    return tmp_path / "test_studyflow.db"


@pytest.fixture
def app(temp_db_path: Path):
    application = create_app(
        "testing",
        config_override={"DATABASE_PATH": str(temp_db_path)},
    )
    yield application


@pytest.fixture
def conn(temp_db_path: Path):
    init_schema(temp_db_path)
    connection = open_connection(temp_db_path)
    try:
        yield connection
    finally:
        connection.close()


def _create_user(conn: sqlite3.Connection, name: str = "Asha Patel", email: str = "asha@university.edu") -> int:
    cur = conn.execute(
        "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?);",
        (name, email, "scrypt:dummy-hash-for-schema-test"),
    )
    conn.commit()
    return cur.lastrowid


def _create_subject(conn: sqlite3.Connection, user_id: int, name: str = "Database Systems", code: str = "CS-304") -> int:
    cur = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color, weekly_target_hours) VALUES (?, ?, ?, ?, ?);",
        (user_id, name, code, "#4338CA", 4.5),
    )
    conn.commit()
    return cur.lastrowid


# ---------------------------------------------------------------------------
# App factory & Blueprints
# ---------------------------------------------------------------------------

def test_all_blueprints_registered(app):
    expected = {
        "main",
        "auth",
        "dashboard",
        "subjects",
        "planner",
        "assignments",
        "exams",
        "tasks",
        "focus",
        "progress",
        "profile",
    }
    assert expected.issubset(set(app.blueprints.keys()))


def test_production_requires_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    # Reload config class attribute directly for this isolated check.
    from app.config import ProductionConfig

    monkeypatch.setattr(ProductionConfig, "SECRET_KEY", "")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production", config_override={"SKIP_DB_INIT": True})


def test_invalid_env_raises_value_error():
    with pytest.raises(ValueError, match="Unknown FLASK_ENV"):
        create_app("nonexistent")


# ---------------------------------------------------------------------------
# Endpoints & custom error handler
# ---------------------------------------------------------------------------

def test_landing_page_and_health_endpoint(app):
    client = app.test_client()

    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "StudyFlow" in html
    assert "Create account" in html
    assert "Log in" in html

    health = client.get("/health")
    assert health.status_code == 200
    payload = health.get_json()
    assert payload == {
        "status": "ok",
        "database": "sqlite",
        "foreign_keys": True,
        "tables": 7,
    }


def test_health_endpoint_returns_503_when_degraded_or_db_error(app, monkeypatch):
    client = app.test_client()

    # Degraded when foreign keys are disabled.
    monkeypatch.setattr("app.routes.main.verify_foreign_keys", lambda _db: False)
    res_degraded = client.get("/health")
    assert res_degraded.status_code == 503
    assert res_degraded.get_json()["status"] == "degraded"
    assert res_degraded.get_json()["foreign_keys"] is False

    # Degraded 503 without leaking details on SQLite error.
    def _boom():
        raise sqlite3.OperationalError("secret /var/data/path failure")

    monkeypatch.setattr("app.routes.main.get_db", _boom)
    res_err = client.get("/health")
    assert res_err.status_code == 503
    assert res_err.get_json() == {"status": "degraded", "database": "sqlite"}
    assert "/var/data" not in res_err.get_data(as_text=True)


def test_init_db_script_exits_zero_with_seven_tables(tmp_path: Path):
    import subprocess
    import sys

    db_file = tmp_path / "cli_init.db"
    res = subprocess.run(
        [sys.executable, "init_db.py", "--db", str(db_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, res.stderr or res.stdout
    assert "Foreign keys enabled: True" in res.stdout
    assert "Tables (7):" in res.stdout


def test_custom_404_page(app):
    client = app.test_client()
    res = client.get("/does-not-exist")
    assert res.status_code == 404
    assert "Page not found" in res.get_data(as_text=True)


# ---------------------------------------------------------------------------
# Schema, indexes & foreign keys
# ---------------------------------------------------------------------------

def test_tables_indexes_and_foreign_keys_enabled(conn: sqlite3.Connection):
    assert verify_foreign_keys(conn) is True

    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
    }
    assert tables == {
        "users",
        "subjects",
        "study_sessions",
        "assignments",
        "exams",
        "tasks",
        "focus_sessions",
    }

    indexes = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' AND name LIKE 'idx_%';"
        ).fetchall()
    }
    assert {
        "idx_subjects_user_id",
        "idx_study_sessions_user_start",
        "idx_study_sessions_user_status_start",
        "idx_study_sessions_subject_id",
        "idx_assignments_user_due",
        "idx_assignments_user_status_due",
        "idx_assignments_subject_id",
        "idx_exams_user_exam_at",
        "idx_exams_subject_id",
        "idx_tasks_user_date",
        "idx_tasks_subject_id",
        "idx_focus_sessions_user_date",
        "idx_focus_sessions_user_mode_date",
        "idx_focus_sessions_subject_id",
    }.issubset(indexes)


def test_init_schema_is_idempotent(temp_db_path: Path):
    init_schema(temp_db_path)
    conn = open_connection(temp_db_path)
    _create_user(conn)
    conn.close()

    # Running init_schema again must keep existing rows intact.
    init_schema(temp_db_path)
    conn = open_connection(temp_db_path)
    count = conn.execute("SELECT COUNT(*) AS c FROM users;").fetchone()["c"]
    conn.close()
    assert count == 1


# ---------------------------------------------------------------------------
# Constraints (TC-01, TC-04, TC-08 style DB checks)
# ---------------------------------------------------------------------------

def test_unique_email_case_insensitive(conn: sqlite3.Connection):
    _create_user(conn, email="asha@university.edu")
    with pytest.raises(sqlite3.IntegrityError):
        _create_user(conn, name="Other", email="ASHA@university.edu")


def test_unique_subject_name_per_user_only(conn: sqlite3.Connection):
    u1 = _create_user(conn, email="u1@university.edu")
    u2 = _create_user(conn, email="u2@university.edu")
    _create_subject(conn, u1, name="Database Systems")

    # Same user, different casing -> rejected (TC-08).
    with pytest.raises(sqlite3.IntegrityError):
        _create_subject(conn, u1, name="database systems")

    # Different user, same subject name -> allowed.
    sub_u2 = _create_subject(conn, u2, name="Database Systems")
    assert sub_u2 > 0


def test_subject_color_and_target_constraints(conn: sqlite3.Connection):
    uid = _create_user(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO subjects (user_id, name, color) VALUES (?, ?, ?);",
            (uid, "Physics", "indigo"),
        )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO subjects (user_id, name, weekly_target_hours) VALUES (?, ?, ?);",
            (uid, "Physics", 50),
        )


def test_session_end_must_be_after_start(conn: sqlite3.Connection):
    uid = _create_user(conn)
    sid = _create_subject(conn, uid)
    # end_at < start_at -> rejected (TC-04).
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at) "
            "VALUES (?, ?, ?, ?, ?);",
            (uid, sid, "Bad range", "2026-12-28T15:00", "2026-12-28T14:00"),
        )
    # end_at == start_at -> rejected.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at) "
            "VALUES (?, ?, ?, ?, ?);",
            (uid, sid, "Zero length", "2026-12-28T15:00", "2026-12-28T15:00"),
        )


def test_assignment_and_task_enum_constraints(conn: sqlite3.Connection):
    uid = _create_user(conn)
    sid = _create_subject(conn, uid)

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO assignments (user_id, subject_id, title, due_at, priority) "
            "VALUES (?, ?, ?, ?, ?);",
            (uid, sid, "Lab 1", "2026-12-30T23:59", "Urgent"),
        )

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO assignments (user_id, subject_id, title, due_at, status) "
            "VALUES (?, ?, ?, ?, ?);",
            (uid, sid, "Lab 1", "2026-12-30T23:59", "Done"),
        )

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO tasks (user_id, subject_id, title, task_date, is_completed) "
            "VALUES (?, ?, ?, ?, ?);",
            (uid, sid, "Read ch 3", "2026-12-28", 2),
        )


def test_orphan_subject_rejected_by_foreign_key(conn: sqlite3.Connection):
    uid = _create_user(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO exams (user_id, subject_id, title, exam_at) VALUES (?, ?, ?, ?);",
            (uid, 99999, "Ghost Exam", "2027-01-10T09:30"),
        )


# ---------------------------------------------------------------------------
# Cascade rules (TC-07)
# ---------------------------------------------------------------------------

def test_delete_subject_cascades_and_sets_tasks_null(conn: sqlite3.Connection):
    uid = _create_user(conn)
    sid = _create_subject(conn, uid)

    conn.execute(
        "INSERT INTO study_sessions (user_id, subject_id, topic, start_at, end_at) "
        "VALUES (?, ?, 'Review', '2026-12-28T09:00', '2026-12-28T10:30');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at) "
        "VALUES (?, ?, 'ER Model', '2026-12-30T23:59');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at, syllabus_notes) "
        "VALUES (?, ?, 'Mid-Term', '2027-01-05T09:30', 'Normalization, SQL');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) "
        "VALUES (?, ?, 'Print notes', '2026-12-28');",
        (uid, sid),
    )
    conn.commit()

    # Delete subject -> sessions, assignments, exams removed; task KEPT with subject_id NULL.
    conn.execute("DELETE FROM subjects WHERE id = ?;", (sid,))
    conn.commit()

    assert conn.execute("SELECT COUNT(*) FROM study_sessions;").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM assignments;").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM exams;").fetchone()[0] == 0
    task = conn.execute("SELECT title, subject_id FROM tasks;").fetchone()
    assert task["title"] == "Print notes"
    assert task["subject_id"] is None


def test_delete_user_cascades_all_child_tables(conn: sqlite3.Connection):
    uid = _create_user(conn)
    sid = _create_subject(conn, uid)
    conn.execute(
        "INSERT INTO study_sessions (user_id, subject_id, start_at, end_at) "
        "VALUES (?, ?, '2026-12-28T09:00', '2026-12-28T10:00');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO assignments (user_id, subject_id, title, due_at) "
        "VALUES (?, ?, 'Homework', '2026-12-30T23:59');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO exams (user_id, subject_id, title, exam_at) "
        "VALUES (?, ?, 'Final', '2027-01-20T09:30');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) "
        "VALUES (?, ?, 'Pack calculator', '2027-01-20');",
        (uid, sid),
    )
    conn.execute(
        "INSERT INTO focus_sessions (user_id, subject_id, mode, duration_minutes, completed_date) "
        "VALUES (?, ?, 'focus', 25, '2027-01-20');",
        (uid, sid),
    )
    conn.commit()

    conn.execute("DELETE FROM users WHERE id = ?;", (uid,))
    conn.commit()

    for table in ("users", "subjects", "study_sessions", "assignments", "exams", "tasks", "focus_sessions"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table};").fetchone()[0] == 0
