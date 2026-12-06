"""Admin changes shared by the command line and the window.

Each function validates and updates only: it neither commits nor writes an
audit row, so the caller does both in its own transaction.
"""

import sqlite3
from dataclasses import dataclass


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


def _box_active(conn: sqlite3.Connection, box_id: str) -> bool:
    """Return whether `box_id` is active; refuse an id with no row."""
    row = conn.execute(
        "SELECT active FROM boxes WHERE box_id = ?", (box_id,)
    ).fetchone()
    if row is None:
        raise Refused(f"no such box: {box_id}")
    return bool(row[0])


def deactivate_box(conn: sqlite3.Connection, box_id: str) -> None:
    """Mark an active box inactive. Its row, credentials and mail stay."""
    if not _box_active(conn, box_id):
        raise Refused(f"box {box_id} is already inactive")
    conn.execute("UPDATE boxes SET active = 0 WHERE box_id = ?", (box_id,))


def reactivate_box(conn: sqlite3.Connection, box_id: str) -> None:
    """Mark an inactive box active again; its existing tokens work again."""
    if _box_active(conn, box_id):
        raise Refused(f"box {box_id} is already active")
    conn.execute("UPDATE boxes SET active = 1 WHERE box_id = ?", (box_id,))


@dataclass(frozen=True)
class BoxInfo:
    box_id: str
    display_name: str
    active: bool
    live_credentials: int


def list_boxes(conn: sqlite3.Connection) -> list[BoxInfo]:
    """Every box, inactive ones included, by id, with its unrevoked credentials."""
    rows = conn.execute(
        "SELECT b.box_id, b.display_name, b.active, COUNT(c.token_hash)"
        " FROM boxes b LEFT JOIN credentials c"
        " ON c.box_id = b.box_id AND c.revoked_at IS NULL"
        " GROUP BY b.box_id ORDER BY b.box_id"
    ).fetchall()
    return [BoxInfo(row[0], row[1], bool(row[2]), row[3]) for row in rows]
