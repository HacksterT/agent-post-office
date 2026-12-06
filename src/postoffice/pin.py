"""Troy's release PIN: a salted scrypt hash in `settings`, checked with a lockout.

The PIN is exactly 4 ASCII digits. Only its hash is stored, as
`scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>` under `pin_hash`. `verify` runs in
its own write transaction, so a failure count and a lockout persist whatever
the caller does next: 5 failures in a row lock every check for 15 minutes,
write `pin_lockout` and record one `pin_lockout` alert in that transaction.
The alert is delivered through `alerts.deliver` only after the commit, from
whatever process made the check. Nothing here logs or prints, and no PIN,
hash or salt appears in an audit row or exception text.
"""

import contextlib
import hashlib
import hmac
import re
import secrets
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from postoffice import alerts, audit

NOT_SET = "Set a release PIN first: postoffice admin set-pin"
MAX_FAILURES = 5
LOCK_MINUTES = 15

HASH_KEY = "pin_hash"
FAILURES_KEY = "pin_failures"
LOCKED_KEY = "pin_locked_until"

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32
SALT_BYTES = 16
# scrypt needs about 128 * n * r * p bytes (16 MiB here); OpenSSL's default
# limit of 32 MiB leaves too little room, so allow 64 MiB.
SCRYPT_MAXMEM = 64 * 1024 * 1024

Clock = Callable[[], datetime]


class Status(NamedTuple):
    """Whether a PIN is set, and the stored lock time while it is in the future."""

    is_set: bool
    locked_until: str | None


def now() -> datetime:
    """Return the current UTC time: the default clock."""
    return datetime.now(UTC)


def valid_pin(text: str) -> bool:
    """Return whether `text` is exactly 4 ASCII digits."""
    return re.fullmatch(r"[0-9]{4}", text) is not None


def hash_pin(pin: str) -> str:
    """Return the stored form of `pin` under a fresh 16-byte salt."""
    if not valid_pin(pin):
        raise ValueError("the PIN must be exactly 4 digits")
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _scrypt(pin, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, SCRYPT_DKLEN)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def status(conn: sqlite3.Connection, *, clock: Clock | None = None) -> Status:
    """Return whether a PIN is set and the lock time while it is in the future."""
    current = (clock or now)()
    locked = _get(conn, LOCKED_KEY)
    if locked is not None and not _later(locked, current):
        locked = None
    return Status(_get(conn, HASH_KEY) is not None, locked)


def set_pin(conn: sqlite3.Connection, pin: str) -> None:
    """Store `pin`'s hash, clear the count and lock, and write `pin_set`.

    Joins the caller's transaction and doesn't commit.
    """
    kind = "changed" if _get(conn, HASH_KEY) is not None else "new"
    _put(conn, HASH_KEY, hash_pin(pin))
    _delete(conn, FAILURES_KEY, LOCKED_KEY)
    audit.record(conn, None, "pin_set", detail=f"kind={kind}")


def verify(conn: sqlite3.Connection, pin: str, *, clock: Clock | None = None) -> bool:
    """Return whether `pin` is the stored PIN, counting a failure.

    Runs in its own BEGIN IMMEDIATE transaction and commits before returning,
    so it raises RuntimeError on a connection with a transaction open. The
    check that locks the PIN then delivers its alert, waiting at most the
    alert command's limit; a failed delivery changes nothing here.
    """
    if conn.in_transaction:
        raise RuntimeError("pin.verify needs a connection with no open transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        result, lockout = _verify(conn, pin, (clock or now)())
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    if lockout is not None:
        with contextlib.suppress(Exception):
            alerts.deliver(lockout, _home(conn))
    return result


def _verify(
    conn: sqlite3.Connection, pin: str, current: datetime
) -> tuple[bool, alerts.Alert | None]:
    """Return the check's result, and the lockout alert when it locked the PIN."""
    stored = _get(conn, HASH_KEY)
    if stored is None:
        return False, None
    locked = _get(conn, LOCKED_KEY)
    if locked is not None:
        if _later(locked, current):
            return False, None
        _delete(conn, LOCKED_KEY, FAILURES_KEY)
    if _matches(stored, pin):
        _delete(conn, FAILURES_KEY)
        return True, None
    failures = int(_get(conn, FAILURES_KEY) or 0) + 1
    audit.record(conn, None, "pin_fail", detail=f"failures={failures}")
    if failures < MAX_FAILURES:
        _put(conn, FAILURES_KEY, str(failures))
        return False, None
    until = _stamp(current + timedelta(minutes=LOCK_MINUTES))
    _put(conn, LOCKED_KEY, until)
    _delete(conn, FAILURES_KEY)
    audit.record(conn, None, "pin_lockout", detail=f"until={until}")
    lockout = alerts.Alert("pin_lockout", None, None, [], None, None, [])
    alerts.record_alert(conn, lockout)
    return False, lockout


def _home(conn: sqlite3.Connection) -> Path:
    """Return the data home of the connection's store: its main file's folder.

    Raises ValueError for a store with no file, so nothing is written elsewhere.
    """
    file = conn.execute("PRAGMA database_list").fetchone()[2]
    if not file:
        raise ValueError("the store has no file")
    return Path(file).parent


def _matches(stored: str, pin: str) -> bool:
    """Compare in constant time; a bad input or stored hash never matches."""
    if not valid_pin(pin):
        return False
    fields = stored.split("$")
    if len(fields) != 6 or fields[0] != "scrypt":
        return False
    try:
        n, r, p = int(fields[1]), int(fields[2]), int(fields[3])
        salt, expected = bytes.fromhex(fields[4]), bytes.fromhex(fields[5])
        digest = _scrypt(pin, salt, n, r, p, len(expected))
    except (ValueError, OverflowError):
        return False
    return hmac.compare_digest(digest, expected)


def _scrypt(pin: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(
        pin.encode("ascii"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=dklen,
        maxmem=SCRYPT_MAXMEM,
    )


def _stamp(moment: datetime) -> str:
    """Format as `db.utc_now` does: ISO 8601 UTC with milliseconds and a Z."""
    return (
        moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    )


def _later(stamp: str, current: datetime) -> bool:
    return datetime.fromisoformat(stamp) > current


def _get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def _put(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def _delete(conn: sqlite3.Connection, *keys: str) -> None:
    conn.executemany("DELETE FROM settings WHERE key = ?", [(key,) for key in keys])
