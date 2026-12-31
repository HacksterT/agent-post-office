"""The SQLite store: opening it, its schema and seed, and timestamps."""

import contextlib
import os
import sqlite3
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path

from postoffice import config

SCHEMA_VERSION = 7

# Boxes present in every new store. Claude boxes are retired: a new store
# starts with the owner only, and every other agent is added with admin.
SEED_SQL = """
INSERT OR IGNORE INTO boxes (box_id, display_name, notify_kind, active) VALUES
  ('troy', 'Troy', 'none', 1);
"""

# Version 2: record each blob's uploader in blob_uploads, which version 1 lacks.
BLOB_UPLOADS_SQL = """
INSERT OR IGNORE INTO blob_uploads (blob_id, box_id, filename, media_type, created_at)
  SELECT blob_id, uploaded_by, filename, media_type, created_at FROM blobs;
"""

# Version 3: repos gain the active flag; every existing repo stays active.
REPOS_ACTIVE_SQL = "ALTER TABLE repos ADD COLUMN active INTEGER NOT NULL DEFAULT 1"

# Version 6: boxes gain the door; every existing box is internal.
BOXES_DOOR_SQL = "ALTER TABLE boxes ADD COLUMN door TEXT NOT NULL DEFAULT 'internal'"


def utc_now() -> str:
    """Return the current UTC time as ISO 8601 with milliseconds and a Z suffix."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _chmod_journal(path: Path) -> None:
    """Make the database's -wal and -shm files 0600 if they exist."""
    for suffix in ("-wal", "-shm"):
        with contextlib.suppress(FileNotFoundError):
            os.chmod(f"{path}{suffix}", 0o600)


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """Return whether `table` has a column named `column`."""
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(row[1] == column for row in rows)


def connect(home: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
    """Open the store in `home` (default: the data home), creating it if missing.

    With no `home`, `config.store_home()` refuses with `StrandedStore`, before
    anything is created, while the live store is still in ~/PostOffice.

    On every open the home is made 0700 and postoffice.db with its -wal and
    -shm files 0600, tightening looser modes; a failed chmod raises. The
    database file is created 0600 before SQLite opens it.

    The schema is applied on every open; it is idempotent. A new store
    (user_version 0) also gets the seed boxes, and a store below version 2
    gets one blob_uploads row per blob from its uploader. A store below
    version 3 gets the repos.active column, every repo active, unless it
    already has one; that check runs under the BEGIN IMMEDIATE write lock, so
    two processes upgrading the same store both succeed. A store below
    version 4 gains the screenings table, and one below version 5 the
    settings table, from the schema itself, its other rows unchanged. A store
    below version 6 gets the boxes.door column, every box internal, unless it
    already has one, checked under the same lock as repos.active, and the
    empty allowed_recipients table from the schema. A store below version 7
    gains the empty screening_reviews table from the schema, its other rows
    unchanged. All of these run in the same transaction that sets
    user_version.
    """
    home = Path(home) if home is not None else config.store_home()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(home, 0o700)
    path = home / "postoffice.db"
    with contextlib.suppress(FileExistsError):
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    os.chmod(path, 0o600)
    _chmod_journal(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        schema = resources.files("postoffice").joinpath("schema.sql").read_text()
        seed = SEED_SQL if version == 0 else ""
        uploads = BLOB_UPLOADS_SQL if version < 2 else ""
        # executescript commits any open transaction before it runs, so the
        # script opens the transaction and leaves it open for the column check.
        conn.executescript(f"BEGIN IMMEDIATE;\n{schema}\n{seed}\n{uploads}\n")
        if version < 3 and not _has_column(conn, "repos", "active"):
            conn.execute(REPOS_ACTIVE_SQL)
        if version < 6 and not _has_column(conn, "boxes", "door"):
            conn.execute(BOXES_DOOR_SQL)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()
        _chmod_journal(path)
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        conn.close()
        raise
    return conn
