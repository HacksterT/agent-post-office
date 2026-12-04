"""The audit log: one append-only row per call, admin command or failed auth."""

import sqlite3

from postoffice import db


def record(
    conn: sqlite3.Connection,
    box_id: str | None,
    action: str,
    message_id: str | None = None,
    detail: str | None = None,
) -> None:
    """Append one audit_log row. Doesn't commit: it joins the caller's transaction.

    `box_id` is the caller from its credential, or None (admin commands, failed
    auth). Keep `detail` short and free of token material (the raw token or the
    full hash) and of message bodies.
    """
    conn.execute(
        "INSERT INTO audit_log (at, box_id, action, message_id, detail)"
        " VALUES (?, ?, ?, ?, ?)",
        (db.utc_now(), box_id, action, message_id, detail),
    )
