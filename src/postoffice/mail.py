"""Mail operations behind the MCP tools: plain functions with no transport.

Tools in `server` read the caller from `context` and call these. None of
these functions commit or write the audit log; the tool does both.
"""

import os
import re
import sqlite3
from typing import TypedDict
from urllib.parse import urlsplit

CARD_SUMMARY_LEN = 200
# SCP-style git remote: [user@]host:path, as in git@github.com:owner/repo.
SCP_PATTERN = re.compile(r"(?:[^@/:]+@)?([^@/:]+):(.+)")


class BoxInfo(TypedDict):
    box_id: str
    display_name: str
    card_summary: str | None


class RepoInfo(TypedDict):
    repo_id: str
    description: str | None


def list_boxes(conn: sqlite3.Connection) -> list[BoxInfo]:
    """Return the active boxes, ordered by id, with the first 200 card characters."""
    rows = conn.execute(
        "SELECT box_id, display_name, card_json FROM boxes"
        " WHERE active = 1 ORDER BY box_id"
    ).fetchall()
    return [
        BoxInfo(
            box_id=box_id,
            display_name=display_name,
            card_summary=None if card_json is None else card_json[:CARD_SUMMARY_LEN],
        )
        for box_id, display_name, card_json in rows
    ]


def list_repos(conn: sqlite3.Connection) -> list[RepoInfo]:
    """Return the registered repos, ordered by id. Never their paths or remotes."""
    rows = conn.execute(
        "SELECT repo_id, description FROM repos ORDER BY repo_id"
    ).fetchall()
    return [
        RepoInfo(repo_id=repo_id, description=description)
        for repo_id, description in rows
    ]


def remote_key(remote: str) -> str | None:
    """Return a comparable key for a git remote URL, or None for an empty one.

    Surrounding whitespace, a trailing `/` and a trailing `.git` are dropped.
    `git@host:owner/repo` and `https://host/owner/repo` both become
    `host/owner/repo`, with the host lowercased. Any other form is compared
    as it stands after the trimming.
    """
    value = remote.strip().rstrip("/")
    value = value.removesuffix(".git").rstrip("/")
    if not value:
        return None
    if "://" in value:
        parts = urlsplit(value)
        if parts.hostname:
            return f"{parts.hostname}/{parts.path.strip('/')}"
        return value
    match = SCP_PATTERN.fullmatch(value)
    if match is not None:
        return f"{match.group(1).lower()}/{match.group(2).strip('/')}"
    return value


def _only(matches: list[str]) -> str | None:
    """Return the single match, or None for none or several."""
    return matches[0] if len(matches) == 1 else None


def resolve_repo(
    conn: sqlite3.Connection, path: str | None, remote: str | None
) -> str | None:
    """Return the registered repo a caller's checkout belongs to, or None.

    `path` (absolute) is matched first, against every `repos.path`, with
    os.path.realpath applied to both sides. Only if no path matches is
    `remote` matched against `repos.remote`, both sides through remote_key.
    Several matches give None: the repo only filters results, so a guess is
    worse than no filter. The repo never affects the caller's identity.
    """
    rows = conn.execute(
        "SELECT repo_id, path, remote FROM repos ORDER BY repo_id"
    ).fetchall()
    if path and "\0" not in path and os.path.isabs(path):
        target = os.path.realpath(path)
        matches = [
            repo_id for repo_id, stored, _ in rows if os.path.realpath(stored) == target
        ]
        if matches:
            return _only(matches)
    key = remote_key(remote) if remote else None
    if key is None:
        return None
    return _only(
        [
            repo_id
            for repo_id, _, stored in rows
            if stored is not None and remote_key(stored) == key
        ]
    )
