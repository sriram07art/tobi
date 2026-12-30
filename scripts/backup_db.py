"""Safe online backup script for StudyFlow's SQLite database.

Uses SQLite's built-in `.backup()` API so backups are consistent even while
Gunicorn is actively serving requests in WAL mode.

Safety properties:
- Opens the source database in read-only URI mode (`?mode=ro`) so the live DB
  is never modified during backup.
- Writes into a temporary file in the destination directory first, verifies both
  `PRAGMA integrity_check;` and `PRAGMA foreign_key_check;`, restricts file
  permissions (`0600`), and atomically promotes the file via `os.replace()`.
- Cleans up incomplete/failed temporary files immediately on any error.
- Uses collision-resistant UTC microsecond timestamps and deterministic
  filename-based retention pruning (default: 14 backups).

Usage:
    python3 scripts/backup_db.py
    python3 scripts/backup_db.py --dest /var/data/backups --keep 14
"""

import argparse
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import BaseConfig  # noqa: E402

BACKUP_PREFIX = "studyflow_backup_"
BACKUP_SUFFIX = ".db"
BACKUP_GLOB = f"{BACKUP_PREFIX}*{BACKUP_SUFFIX}"


def _next_backup_path(dest_dir: Path, timestamp: str) -> Path:
    """Return a collision-resistant, lexicographically sortable backup path."""
    candidate = dest_dir / f"{BACKUP_PREFIX}{timestamp}{BACKUP_SUFFIX}"
    if not candidate.exists():
        return candidate

    counter = 1
    while True:
        candidate = dest_dir / f"{BACKUP_PREFIX}{timestamp}_{counter:02d}{BACKUP_SUFFIX}"
        if not candidate.exists():
            return candidate
        counter += 1


def _restrict_permissions(path: Path) -> None:
    """Apply owner-only read/write permissions (0600) where supported by the OS."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        # Non-POSIX filesystems may ignore chmod; continue safely.
        pass


def verify_backup(conn: sqlite3.Connection) -> None:
    """Verify physical page integrity and foreign-key relationships on a backup."""
    check_row = conn.execute("PRAGMA integrity_check;").fetchone()
    check_val = check_row[0] if check_row else "no result"
    if check_val != "ok":
        raise RuntimeError(f"Backup integrity check failed: {check_val}")

    fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
    if fk_errors:
        raise RuntimeError(
            f"Backup foreign-key check failed ({len(fk_errors)} violation(s) found)."
        )


def _prune_old_backups(dest_dir: Path, keep: int) -> list[Path]:
    """Delete older backups beyond `keep`, ordered deterministically by filename."""
    if keep == 0:
        return []
    backups = sorted(dest_dir.glob(BACKUP_GLOB), key=lambda p: p.name, reverse=True)
    removed: list[Path] = []
    for old in backups[keep:]:
        old.unlink(missing_ok=True)
        removed.append(old)
    return removed


def backup_sqlite(source_path: Path, dest_dir: Path, keep: int = 14) -> Path:
    """Create a verified, atomic SQLite backup and prune older backups beyond `keep`."""
    if keep < 0:
        raise ValueError("keep must be 0 or a positive integer.")

    source_resolved = source_path.resolve()
    if not source_resolved.exists():
        raise FileNotFoundError(f"Source database does not exist: {source_resolved}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%fZ")
    final_path = _next_backup_path(dest_dir, timestamp)

    # Create the temp file inside dest_dir so os.replace() stays atomic on the same mount.
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{BACKUP_PREFIX}",
        suffix=".db.tmp",
        dir=str(dest_dir),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    _restrict_permissions(tmp_path)

    source_uri = f"{source_resolved.as_uri()}?mode=ro"
    src: sqlite3.Connection | None = None
    dst: sqlite3.Connection | None = None
    promoted = False

    try:
        src = sqlite3.connect(source_uri, uri=True, timeout=10.0)
        dst = sqlite3.connect(str(tmp_path), timeout=10.0)
        dst.execute("PRAGMA busy_timeout = 5000;")

        src.backup(dst)
        verify_backup(dst)

        dst.close()
        dst = None
        src.close()
        src = None

        _restrict_permissions(tmp_path)
        os.replace(tmp_path, final_path)
        promoted = True
    finally:
        if dst is not None:
            dst.close()
        if src is not None:
            src.close()
        if not promoted:
            tmp_path.unlink(missing_ok=True)

    if keep > 0:
        _prune_old_backups(dest_dir, keep=keep)

    return final_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a safe SQLite backup of StudyFlow.")
    parser.add_argument(
        "--db",
        default=BaseConfig.DATABASE_PATH,
        help=f"Source SQLite DB path (default: {BaseConfig.DATABASE_PATH}).",
    )
    parser.add_argument(
        "--dest",
        default=str(PROJECT_ROOT / "backups"),
        help="Destination folder for backups (default: backups/).",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=14,
        help="Maximum number of recent backups to retain (default: 14; 0 disables pruning).",
    )
    args = parser.parse_args()

    out = backup_sqlite(Path(args.db), Path(args.dest), keep=args.keep)
    print(f"Verified backup created: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
