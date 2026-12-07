"""The open counter: Troy's PIN lets tunnel mail through unheld for 60 minutes.

The counter's state is one `settings` row, `counter_open_until`, holding the
time it closes in `db.utc_now()` format. It is open only while that time is
later than now, and a value that is not a timestamp with a UTC offset reads as
closed: nothing runs when it passes, so an expired or unreadable row may stay
until the next open or close. While it is open `screener.held` holds no
letter, and the `send` tool still Certifies an over-limit tunnel letter at
once. Opening takes the release PIN through `pin.verify`, so wrong PINs count
toward the same lockout as releases; closing needs no PIN, since it only makes
the post office stricter. Agents never see the counter.
"""

import sqlite3
from datetime import timedelta

from postoffice import admin, audit, pin

COUNTER_KEY = "counter_open_until"
OPEN_MINUTES = 60


def open_until(
    conn: sqlite3.Connection, *, clock: pin.Clock | None = None
) -> str | None:
    """Return the time the counter closes while it is open, else None.

    A stored value that can't be read as a time to compare with now (not a
    timestamp, or one without a UTC offset) reads as closed. Only reads, in
    the caller's transaction, and never repairs the row.
    """
    until = pin._get(conn, COUNTER_KEY)
    if until is None:
        return None
    try:
        is_open = pin._later(until, (clock or pin.now)())
    except (ValueError, TypeError):
        return None
    return until if is_open else None


def open_counter(
    conn: sqlite3.Connection,
    pin_text: str,
    *,
    via: str | None = None,
    clock: pin.Clock | None = None,
) -> str:
    """Open the counter for OPEN_MINUTES with the PIN; return the closing time.

    Checks, in order, that a PIN is set and the PIN with `pin.verify`, which
    commits its own count, so `conn` must have no transaction open. A wrong
    PIN raises WrongPin, or PinLocked when that check (the fifth wrong one)
    or an earlier one locked entry. Opening an open counter moves its end.
    The setting and one `counter_open` audit row are written in one
    transaction; `via` is added to the row's detail.
    """
    current = clock or pin.now
    if not pin.status(conn, clock=current).is_set:
        raise admin.Refused(pin.NOT_SET)
    if not pin.verify(conn, pin_text, clock=current):
        locked = pin.status(conn, clock=current).locked_until
        if locked is not None:
            raise admin.PinLocked(locked)
        raise admin.WrongPin
    until = pin._stamp(current() + timedelta(minutes=OPEN_MINUTES))
    detail = f"until={until}" if via is None else f"until={until} via={via}"
    with conn:
        pin._put(conn, COUNTER_KEY, until)
        audit.record(conn, None, "counter_open", detail=detail)
    return until


def close_counter(conn: sqlite3.Connection, *, via: str | None = None) -> bool:
    """Close an open counter; return whether it was open.

    Deletes the setting and writes one `counter_close` audit row in the
    caller's transaction. A closed counter (never opened, or expired) writes
    nothing.
    """
    if open_until(conn) is None:
        return False
    pin._delete(conn, COUNTER_KEY)
    audit.record(
        conn, None, "counter_close", detail="" if via is None else f"via={via}"
    )
    return True
