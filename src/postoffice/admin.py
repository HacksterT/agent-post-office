"""Admin changes shared by the command line and the window.

Each function validates and updates only: it neither commits nor writes an
audit row, so the caller does both in its own transaction.
"""

import sqlite3


class Refused(Exception):
    """A refused command. The message is printed as `postoffice: <message>`."""


def _repo_active(conn: sqlite3.Connection, repo_id: str) -> bool:
    """Return whether `repo_id` is active; refuse an id with no row."""
    row = conn.execute(
        "SELECT active FROM repos WHERE repo_id = ?", (repo_id,)
    ).fetchone()
    if row is None:
        raise Refused(f"no such repo: {repo_id}")
    return bool(row[0])


def deactivate_repo(conn: sqlite3.Connection, repo_id: str) -> None:
    """Mark an active repo inactive. Its row and its mail stay as they are."""
    if not _repo_active(conn, repo_id):
        raise Refused(f"repo {repo_id} is already inactive")
    conn.execute("UPDATE repos SET active = 0 WHERE repo_id = ?", (repo_id,))


def reactivate_repo(conn: sqlite3.Connection, repo_id: str) -> None:
    """Mark an inactive repo active again."""
    if _repo_active(conn, repo_id):
        raise Refused(f"repo {repo_id} is already active")
    conn.execute("UPDATE repos SET active = 1 WHERE repo_id = ?", (repo_id,))
