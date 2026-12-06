"""Admin changes shared by the command line and the window.

Each function validates and updates only: it neither commits nor writes an
audit row, so the caller does both in its own transaction.
"""

import os
import re
import sqlite3
from dataclasses import dataclass

from postoffice import ids, shim

NOT_REPO_CHARACTER = re.compile(r"[^a-z0-9_-]")


class Refused(Exception):
    """A refused command. The message is printed as `postoffice: <message>`."""


def add_box(conn: sqlite3.Connection, box_id: str, display_name: str) -> None:
    """Add an active box."""
    if not ids.valid_name(box_id):
        raise Refused(f"invalid box id: {box_id}")
    if conn.execute("SELECT 1 FROM boxes WHERE box_id = ?", (box_id,)).fetchone():
        raise Refused(f"box already exists: {box_id}")
    conn.execute(
        "INSERT INTO boxes (box_id, display_name, notify_kind, active)"
        " VALUES (?, ?, 'none', 1)",
        (box_id, display_name),
    )


def add_repo(
    conn: sqlite3.Connection,
    repo_id: str,
    path: str,
    remote: str | None,
    description: str | None,
) -> str:
    """Register a repo by absolute path; return the stored, normalized path.

    Any userinfo in a `scheme://` remote is removed before it is stored.
    """
    if not ids.valid_name(repo_id):
        raise Refused(f"invalid repo id: {repo_id}")
    if not os.path.isabs(path):
        raise Refused(f"repo path must be absolute: {path}")
    path = os.path.normpath(path)
    row = conn.execute(
        "SELECT active FROM repos WHERE repo_id = ?", (repo_id,)
    ).fetchone()
    if row is not None and not row[0]:
        raise Refused(
            f"repo {repo_id} exists but is inactive; reactivate it with"
            f" postoffice admin reactivate-repo {repo_id}"
        )
    if row is not None:
        raise Refused(f"repo already exists: {repo_id}")
    row = conn.execute(
        "SELECT repo_id, active FROM repos WHERE path = ?", (path,)
    ).fetchone()
    if row is not None and not row[1]:
        raise Refused(
            f"path {path} is registered to inactive repo {row[0]}; reactivate it"
            f" with postoffice admin reactivate-repo {row[0]}"
        )
    if row is not None:
        raise Refused(f"path {path} is already registered as {row[0]}")
    stored_remote = None if remote is None else shim.strip_userinfo(remote)
    conn.execute(
        "INSERT INTO repos (repo_id, path, remote, description) VALUES (?, ?, ?, ?)",
        (repo_id, path, stored_remote, description),
    )
    return path


def derive_repo_id(folder_name: str) -> str:
    """Derive a repo id from a folder name; refuse a name that gives no valid id.

    The name is lowercased, each character outside `[a-z0-9_-]` becomes `-`,
    and leading `-` and `_` are dropped.
    """
    repo_id = NOT_REPO_CHARACTER.sub("-", folder_name.lower()).lstrip("-_")
    if not ids.valid_name(repo_id):
        raise Refused("the folder name does not give a valid repo id")
    return repo_id


def origin_remote(path: str) -> str | None:
    """Return the `origin` URL of the repo at `path` without userinfo, or None.

    A git that fails or times out, a missing `origin` and a path outside a
    git repo all give None. The path is a git argument, never shell text.
    """
    remote = shim.git("-C", path, "remote", "get-url", "origin")
    return None if remote is None else shim.strip_userinfo(remote)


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
class RepoInfo:
    repo_id: str
    path: str
    remote: str | None
    description: str | None
    active: bool


def list_repos(conn: sqlite3.Connection) -> list[RepoInfo]:
    """Every repo, inactive ones included, by id."""
    rows = conn.execute(
        "SELECT repo_id, path, remote, description, active FROM repos ORDER BY repo_id"
    ).fetchall()
    return [RepoInfo(row[0], row[1], row[2], row[3], bool(row[4])) for row in rows]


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
