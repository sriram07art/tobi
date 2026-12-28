"""Safe online backup script for StudyFlow's SQLite database.

Uses SQLite's built-in `.backup()` API so backups are consistent even while
Gunicorn is actively serving requests in WAL mode.

Usage:
    python3 scripts/backup_db.py
    python3 scripts/backup_db.py --dest backups --keep 14
"""

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import BaseConfig  # noqa: E402


def backup_sqlite(source_path: Path, dest_dir: Path, keep: int = 14) -> Path:
    """Create a timestamped SQLite backup and prune old backups beyond `keep`."""
    if not source_path.exists():
        raise FileNotFoundError(f"Source database does not exist: {source_path}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = dest_dir / f"studyflow_backup_{timestamp}.db"

    src = sqlite3.connect(str(source_path), timeout=10.0)
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
        # Verify the backup file integrity immediately.
        check = dst.execute("PRAGMA integrity_check;").fetchone()[0]
        if check != "ok":
            raise RuntimeError(f"Backup integrity check failed: {check}")
    finally:
        dst.close()
        src.close()

    # Keep only the newest `keep` backups to avoid filling small hosting disks.
    if keep > 0:
        backups = sorted(dest_dir.glob("studyflow_backup_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in backups[keep:]:
            old.unlink(missing_ok=True)

    return backup_path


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
        help="Maximum number of recent backups to retain (default: 14).",
    )
    args = parser.parse_args()

    out = backup_sqlite(Path(args.db), Path(args.dest), keep=args.keep)
    print(f"Verified backup created: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
