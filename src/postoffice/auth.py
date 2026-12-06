"""Bearer tokens: issued once, stored only as sha256 hashes, resolved to a box.

None of these functions commit: they join the caller's transaction, so a
credential change and its audit row commit together.
"""

import hashlib
import hmac
import re
import secrets
import sqlite3

from postoffice import db, ids

TOKEN_PREFIX = "po_"
MIN_PREFIX_LEN = 8
HEX_PATTERN = re.compile(r"[0-9a-f]+")
# A box's door is the one listener (`postoffice serve --door`) its tokens work on.
DOORS = ("internal", "tunnel")


class AuthError(Exception):
    """A refused credential operation. The message is safe to show the user."""


def hash_token(raw_token: str) -> str:
    """Return the sha256 hex of the whole token, `po_` included."""
    return hashlib.sha256(raw_token.encode()).hexdigest()


def check_box(conn: sqlite3.Connection, box_id: str) -> None:
    """Raise AuthError unless `box_id` is a valid id of a box in the store."""
    if not ids.valid_name(box_id):
        raise AuthError(f"invalid box id: {box_id}")
    row = conn.execute("SELECT 1 FROM boxes WHERE box_id = ?", (box_id,)).fetchone()
    if row is None:
        raise AuthError(f"unknown box: {box_id}")


def issue_token(conn: sqlite3.Connection, box_id: str, label: str | None = None) -> str:
    """Store a new credential for `box_id` and return its raw token.

    Only the token's hash is stored. A box may hold several live credentials;
    issuing one doesn't revoke the others.
    """
    check_box(conn, box_id)
    raw_token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO credentials (token_hash, box_id, label, created_at, revoked_at)"
        " VALUES (?, ?, ?, ?, NULL)",
        (hash_token(raw_token), box_id, label, db.utc_now()),
    )
    return raw_token


def revoke(conn: sqlite3.Connection, token_hash_prefix: str) -> tuple[str, str]:
    """Revoke the one credential whose hash starts with `token_hash_prefix`.

    The prefix is matched against every credential, live or revoked. Returns
    the credential's box id and 8-character hash prefix. Raises AuthError,
    changing nothing, for a prefix that is too short, not hex, unmatched or
    ambiguous, or whose credential is already revoked.
    """
    prefix = token_hash_prefix.lower()
    if len(prefix) < MIN_PREFIX_LEN:
        raise AuthError(f"hash prefix must be at least {MIN_PREFIX_LEN} characters")
    if HEX_PATTERN.fullmatch(prefix) is None:
        raise AuthError("hash prefix must be hex")
    rows = conn.execute(
        "SELECT token_hash, box_id, revoked_at FROM credentials"
        " WHERE substr(token_hash, 1, ?) = ?",
        (len(prefix), prefix),
    ).fetchall()
    if not rows:
        raise AuthError(f"no credential matches {prefix}")
    if len(rows) > 1:
        raise AuthError(f"ambiguous prefix {prefix}: matches {len(rows)} credentials")
    token_hash, box_id, revoked_at = rows[0]
    if revoked_at is not None:
        raise AuthError(f"credential {token_hash[:MIN_PREFIX_LEN]} is already revoked")
    conn.execute(
        "UPDATE credentials SET revoked_at = ? WHERE token_hash = ?",
        (db.utc_now(), token_hash),
    )
    return box_id, token_hash[:MIN_PREFIX_LEN]


def box_door(conn: sqlite3.Connection, box_id: str) -> str | None:
    """Return the stored door of `box_id`, or None for an unknown box."""
    row = conn.execute("SELECT door FROM boxes WHERE box_id = ?", (box_id,)).fetchone()
    return None if row is None else str(row[0])


def credential_live(conn: sqlite3.Connection, token_hash: str, door: str) -> bool:
    """Return whether the credential is unrevoked and its box active and on `door`.

    For a long-lived request authenticated once: `/events` asks again before
    each event and heartbeat, so a revoke, a deactivation or a move of the box
    to the other door cuts it off. `door` is the listener's.
    """
    row = conn.execute(
        "SELECT 1 FROM credentials c JOIN boxes b ON b.box_id = c.box_id"
        " WHERE c.token_hash = ? AND c.revoked_at IS NULL AND b.active = 1"
        " AND b.door = ?",
        (token_hash, door),
    ).fetchone()
    return row is not None


def resolve_caller(conn: sqlite3.Connection, raw_token: object) -> str | None:
    """Return the box id a presented token belongs to, or None.

    None unless the token's credential exists, is live, and its box is
    active. Never raises for bad input and doesn't write to the audit log.
    """
    if not isinstance(raw_token, str) or not raw_token:
        return None
    try:
        computed = hash_token(raw_token)
    except UnicodeEncodeError:
        return None
    row = conn.execute(
        "SELECT c.token_hash, c.revoked_at, b.box_id, b.active"
        " FROM credentials c JOIN boxes b ON b.box_id = c.box_id"
        " WHERE c.token_hash = ?",
        (computed,),
    ).fetchone()
    if row is None:
        return None
    stored, revoked_at, box_id, active = row
    # The lookup is by hash; the constant-time compare is defence in depth.
    if not hmac.compare_digest(stored, computed):
        return None
    if revoked_at is not None or active != 1:
        return None
    return str(box_id)
