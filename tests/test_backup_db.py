"""Isolated unit tests for scripts/backup_db.py and backup .gitignore safety.

Uses ONLY temporary SQLite databases inside pytest's `tmp_path`.
Never reads, copies, modifies, or deletes `instance/studyflow.db`.
"""

import os
import sqlite3
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.db import init_schema, open_connection
from scripts.backup_db import backup_sqlite, verify_backup


def _make_wal_db(db_path: Path) -> Path:
    init_schema(db_path)
    conn = open_connection(db_path)
    uid = conn.execute(
        "INSERT INTO users (full_name, email, password_hash) VALUES (?, ?, ?);",
        ("Backup Test User", "backup@u.edu", "hashed-pw"),
    ).lastrowid
    sid = conn.execute(
        "INSERT INTO subjects (user_id, name, code, color) VALUES (?, ?, ?, ?);",
        (uid, "Operating Systems", "CS304", "#8B5CF6"),
    ).lastrowid
    conn.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) VALUES (?, ?, ?, ?);",
        (uid, sid, "Read chapter 3", "2026-12-30"),
    )
    conn.commit()
    conn.close()
    return db_path


def test_backup_success_wal_readonly_permissions_and_schema(tmp_path: Path):
    src_db = _make_wal_db(tmp_path / "live.db")
    dest = tmp_path / "backups"

    # Hold an open writer connection with committed WAL data while backing up.
    writer = open_connection(src_db)
    writer.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) VALUES (?, ?, ?, ?);",
        (1, 1, "Committed in WAL", "2026-12-30"),
    )
    writer.commit()
    try:
        src_mtime_before = src_db.stat().st_mtime_ns
        backup_path = backup_sqlite(src_db, dest, keep=14)
        src_mtime_after = src_db.stat().st_mtime_ns
    finally:
        writer.close()

    assert backup_path.exists()
    assert backup_path.parent == dest
    assert backup_path.name.startswith("studyflow_backup_")
    assert backup_path.name.endswith("Z.db")
    # Zero leftover temp files.
    assert list(dest.glob("*.tmp")) == []
    # Restrictive 0600 permissions applied on POSIX.
    if os.name == "posix":
        mode = stat.S_IMODE(backup_path.stat().st_mode)
        assert mode == 0o600
    # Source DB untouched during backup (measured before writer.close() checkpoints WAL).
    assert src_mtime_after == src_mtime_before

    # Verify restored/backup DB contains all 7 tables and the WAL-committed row.
    check = sqlite3.connect(f"{backup_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        verify_backup(check)
        tables = [
            r[0]
            for r in check.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%';"
            ).fetchall()
        ]
        assert len(tables) == 7
        titles = [r[0] for r in check.execute("SELECT title FROM tasks ORDER BY id;").fetchall()]
        assert "Committed in WAL" in titles
    finally:
        check.close()


def test_backup_integrity_failure_cleans_up_temp_file(tmp_path: Path, monkeypatch):
    src_db = _make_wal_db(tmp_path / "live.db")
    dest = tmp_path / "backups"

    def _fail_integrity(conn):
        raise RuntimeError("Backup integrity check failed: mock corruption")

    monkeypatch.setattr("scripts.backup_db.verify_backup", _fail_integrity)

    with pytest.raises(RuntimeError, match="integrity check failed"):
        backup_sqlite(src_db, dest, keep=14)

    assert list(dest.glob("studyflow_backup_*.db")) == []
    assert list(dest.glob("*.tmp")) == []


def test_backup_foreign_key_failure_cleans_up_temp_file(tmp_path: Path):
    src_db = _make_wal_db(tmp_path / "orphan.db")
    dest = tmp_path / "backups"

    # Intentionally insert an orphaned FK row on the isolated test DB.
    conn = sqlite3.connect(str(src_db))
    conn.execute("PRAGMA foreign_keys = OFF;")
    conn.execute(
        "INSERT INTO tasks (user_id, subject_id, title, task_date) VALUES (?, ?, ?, ?);",
        (9999, 8888, "Orphan task", "2026-12-30"),
    )
    conn.commit()
    conn.close()

    with pytest.raises(RuntimeError, match="foreign-key check failed"):
        backup_sqlite(src_db, dest, keep=14)

    assert list(dest.glob("studyflow_backup_*.db")) == []
    assert list(dest.glob("*.tmp")) == []


def test_backup_filename_collision_resistance(tmp_path: Path, monkeypatch):
    src_db = _make_wal_db(tmp_path / "live.db")
    dest = tmp_path / "backups"

    class _FrozenDatetime:
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 30, 5, 47, 0, 123456, tzinfo=timezone.utc)

    monkeypatch.setattr("scripts.backup_db.datetime", _FrozenDatetime)

    b1 = backup_sqlite(src_db, dest, keep=14)
    b2 = backup_sqlite(src_db, dest, keep=14)
    b3 = backup_sqlite(src_db, dest, keep=14)

    assert len({b1.name, b2.name, b3.name}) == 3
    assert b1.exists() and b2.exists() and b3.exists()
    assert b1.name == "studyflow_backup_20261230_054700_123456Z.db"
    assert b2.name == "studyflow_backup_20261230_054700_123456Z_01.db"
    assert b3.name == "studyflow_backup_20261230_054700_123456Z_02.db"


def test_backup_deterministic_retention_by_filename(tmp_path: Path):
    src_db = _make_wal_db(tmp_path / "live.db")
    dest = tmp_path / "backups"
    dest.mkdir(parents=True, exist_ok=True)

    # Create 4 older backups whose mtimes are artificially NEWER than a newer filename
    # to prove retention sorts deterministically by filename, not st_mtime.
    names = [
        "studyflow_backup_20261201_000000_000001Z.db",
        "studyflow_backup_20261202_000000_000001Z.db",
        "studyflow_backup_20261203_000000_000001Z.db",
        "studyflow_backup_20261204_000000_000001Z.db",
    ]
    for i, name in enumerate(names):
        p = dest / name
        p.write_bytes(b"placeholder")
        future_ts = 1900000000 + (len(names) - i) * 100
        os.utime(p, (future_ts, future_ts))

    newest = backup_sqlite(src_db, dest, keep=3)
    remaining = sorted(p.name for p in dest.glob("studyflow_backup_*.db"))
    assert len(remaining) == 3
    assert remaining == [
        "studyflow_backup_20261203_000000_000001Z.db",
        "studyflow_backup_20261204_000000_000001Z.db",
        newest.name,
    ]


def test_backup_missing_source_and_invalid_keep(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        backup_sqlite(tmp_path / "does_not_exist.db", tmp_path / "backups")

    src_db = _make_wal_db(tmp_path / "live.db")
    with pytest.raises(ValueError, match="keep must be 0 or a positive integer"):
        backup_sqlite(src_db, tmp_path / "backups", keep=-1)


def test_backup_files_are_ignored_by_git():
    for sample in ("backups/studyflow_backup_20261230_000000_000000Z.db", "studyflow_backup_local.db", "temp.db.tmp"):
        res = subprocess.run(
            ["git", "check-ignore", "-q", sample],
            check=False,
        )
        assert res.returncode == 0, f"Expected {sample} to be ignored by .gitignore"
