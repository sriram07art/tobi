"""Standalone database initialization script for StudyFlow.

Run this script from the project root to create the SQLite database file,
enable foreign key constraints, and verify all tables and indexes:

    python3 init_db.py
    python3 init_db.py --reset     # WARNING: deletes all existing data!
    python3 init_db.py --db /path/to/custom.db
"""

import argparse
import sys
from pathlib import Path

from app.config import BaseConfig
from app.db import init_schema, open_connection, reset_database, verify_foreign_keys


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Initialize the StudyFlow SQLite database with foreign keys enabled."
    )
    parser.add_argument(
        "--db",
        default=BaseConfig.DATABASE_PATH,
        help=f"Path to the SQLite database file (default: {BaseConfig.DATABASE_PATH}).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop existing tables and recreate them (DESTROYS ALL DATA).",
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    if args.reset:
        reset_database(db_path)
        action = "Reset and initialized"
    else:
        init_schema(db_path)
        action = "Initialized"

    conn = open_connection(db_path)
    try:
        fk_enabled = verify_foreign_keys(conn)
        tables = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name;"
            ).fetchall()
        ]
        indexes = [
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' "
                "AND name LIKE 'idx_%' ORDER BY name;"
            ).fetchall()
        ]
    finally:
        conn.close()

    print(f"{action} database: {db_path}")
    print(f"Foreign keys enabled: {fk_enabled}")
    print(f"Tables ({len(tables)}): {', '.join(tables)}")
    print(f"Indexes ({len(indexes)}): {', '.join(indexes)}")

    return 0 if fk_enabled and len(tables) >= 7 else 1


if __name__ == "__main__":
    sys.exit(main())
