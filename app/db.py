"""Database helper module for SQLite connections and schema initialization.

Why SQLite via Python's built-in `sqlite3`?
- Beginner-friendly: zero separate database server to install or administer.
- Safe: supports parameterized queries (`?`), transactions, CHECK constraints,
  foreign keys, and WAL journal mode for reliable concurrent reads.
- Portable: all data lives in a single file pointed to by `DATABASE_PATH`.
"""

import sqlite3
from pathlib import Path

import click
from flask import Flask, current_app, g


def open_connection(database_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys, Row dict access, and WAL mode."""
    db_path = Path(database_path)
    # Ensure the parent directory (e.g. `instance/`) exists before connecting.
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        str(db_path),
        detect_types=sqlite3.PARSE_DECLTYPES,
        timeout=10.0,
    )
    # Allow accessing columns by name: row["email"] instead of row[2].
    conn.row_factory = sqlite3.Row
    # SQLite disables foreign keys per connection unless explicitly turned on.
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    # Keep reads responsive while a write is in progress (skip for :memory:).
    if str(database_path) != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    return conn


def get_db() -> sqlite3.Connection:
    """Return the current request's database connection (creating it if needed)."""
    if "db" not in g:
        g.db = open_connection(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(exception: BaseException | None = None) -> None:
    """Close the database connection at the end of a request or app context."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_schema(database_path: str | Path, schema_path: str | Path | None = None) -> None:
    """Create all tables and indexes defined in `app/schema.sql`.

    This function is safe to run repeatedly because all DDL statements use
    `IF NOT EXISTS`. Existing student data is preserved.
    """
    if schema_path is None:
        schema_path = Path(__file__).resolve().parent / "schema.sql"

    sql_script = Path(schema_path).read_text(encoding="utf-8")
    conn = open_connection(database_path)
    try:
        conn.executescript(sql_script)
        # Verify foreign keys remain enabled after executescript.
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.commit()
    finally:
        conn.close()


def reset_database(database_path: str | Path, schema_path: str | Path | None = None) -> None:
    """DROP all StudyFlow tables and recreate them cleanly (dev/testing only)."""
    conn = open_connection(database_path)
    try:
        conn.execute("PRAGMA foreign_keys = OFF;")
        conn.executescript(
            """
            DROP TABLE IF EXISTS focus_sessions;
            DROP TABLE IF EXISTS tasks;
            DROP TABLE IF EXISTS exams;
            DROP TABLE IF EXISTS assignments;
            DROP TABLE IF EXISTS study_sessions;
            DROP TABLE IF EXISTS subjects;
            DROP TABLE IF EXISTS users;
            """
        )
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.commit()
    finally:
        conn.close()

    init_schema(database_path, schema_path)


def verify_foreign_keys(conn: sqlite3.Connection) -> bool:
    """Return True if `PRAGMA foreign_keys` is enabled on the connection."""
    row = conn.execute("PRAGMA foreign_keys;").fetchone()
    return bool(row and row[0] == 1)


@click.command("init-db")
@click.option(
    "--reset",
    is_flag=True,
    default=False,
    help="Drop existing tables and recreate them (DESTROYS ALL DATA).",
)
def init_db_command(reset: bool) -> None:
    """Flask CLI command: `flask --app run init-db [--reset]`."""
    db_path = current_app.config["DATABASE_PATH"]
    if reset:
        click.confirm(
            f"This will DELETE all data in '{db_path}'. Continue?",
            abort=True,
        )
        reset_database(db_path)
        click.echo(f"Database reset and initialized at: {db_path}")
    else:
        init_schema(db_path)
        click.echo(f"Database initialized at: {db_path}")


def register_db(app: Flask) -> None:
    """Attach database teardown and CLI command hooks to the Flask app."""
    app.teardown_appcontext(close_db)
    app.cli.add_command(init_db_command)
