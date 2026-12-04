"""ack: idempotence, its effect on check_box, and the bounded, scanned note."""

import sqlite3
from typing import Any

import pytest

from postoffice import db, ids, mail
from tests.helpers import audit_entries, call, deliveries, issue, mcp_session, send

GITHUB_TOKEN = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"


def ack(conn: sqlite3.Connection, box_id: str, message_id: str, **kwargs: Any) -> None:
    with conn:
        mail.ack(conn, box_id, message_id, **kwargs)


def counts(conn: sqlite3.Connection) -> list[Any]:
    return [
        conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("messages", "deliveries", "audit_log")
    ]


def stored_text(conn: sqlite3.Connection, *tables: str) -> str:
    return "".join(
        repr(conn.execute(f"SELECT * FROM {table}").fetchall()) for table in tables
    )


def test_ack_is_idempotent(conn, clock):
    message_id = send(conn, "troy")["message_id"]
    ack(conn, "claude_desktop", message_id)
    first = deliveries(conn, message_id)[0]
    assert first[3] is not None
    ack(conn, "claude_desktop", message_id)
    assert deliveries(conn, message_id)[0] == first
    assert first[2] is None


def test_acked_message_leaves_check_box(conn):
    acked = send(conn, "troy", summary="acked")["message_id"]
    pending = send(conn, "troy", summary="pending")["message_id"]
    ack(conn, "claude_desktop", acked)
    for kwargs in ({}, {"include_read": True}, {"include_read": True, "repo": "*"}):
        headers = mail.check_box(conn, "claude_desktop", None, **kwargs)
        assert [header["message_id"] for header in headers] == [pending]


def test_ack_marks_only_the_callers_delivery(conn):
    sent = send(conn, "troy", to=["claude_desktop", "claude_code"])
    ack(conn, "claude_code", sent["message_id"])
    rows = {row[0]: row for row in deliveries(conn, sent["message_id"])}
    assert rows["claude_code"][3] is not None
    assert rows["claude_desktop"][3] is None


def test_note_length_is_bounded(conn):
    message_id = send(conn, "troy")["message_id"]
    before = counts(conn)
    for note in ("x" * 501, 5, ["x"]):
        with pytest.raises(mail.MailError) as error:
            ack(conn, "claude_desktop", message_id, note=note)
        assert "500" in str(error.value)
    assert counts(conn) == before
    assert deliveries(conn, message_id)[0][3] is None
    ack(conn, "claude_desktop", message_id, note="x" * 500)
    assert deliveries(conn, message_id)[0][3] is not None


def test_secret_note_is_rejected_and_nothing_is_written(conn):
    message_id = send(conn, "troy")["message_id"]
    before = counts(conn)
    note = f"done, token {GITHUB_TOKEN}"
    with pytest.raises(mail.SecretFound) as error:
        ack(conn, "claude_desktop", message_id, note=note)
    assert error.value.pattern == "github_token"
    assert GITHUB_TOKEN not in str(error.value)
    assert counts(conn) == before
    assert deliveries(conn, message_id)[0][3] is None
    assert GITHUB_TOKEN not in stored_text(conn, "messages", "deliveries", "audit_log")


def test_note_is_checked_before_the_id(conn):
    with pytest.raises(mail.SecretFound):
        ack(conn, "claude_desktop", ids.new_ulid(), note=GITHUB_TOKEN)
    with pytest.raises(mail.MailError) as error:
        ack(conn, "claude_desktop", ids.new_ulid(), note="x" * 501)
    assert str(error.value) != mail.NOT_FOUND


@pytest.mark.anyio
async def test_ack_over_mcp_is_ok_twice_with_one_row_each(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "hi", "parts": [{"text": "x"}]},
        )
    message_id = sent["message_id"]
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        before = audit_entries()
        assert await call(session, "ack", {"message_id": message_id}) == {"ok": True}
        assert audit_entries()[len(before) :] == [
            ("claude_desktop", "ack", message_id, None)
        ]
        conn = db.connect()
        try:
            acked_at = deliveries(conn, message_id)[0][3]
        finally:
            conn.close()
        assert acked_at is not None

        before = audit_entries()
        arguments = {"message_id": message_id, "note": "handled it"}
        assert await call(session, "ack", arguments) == {"ok": True}
        assert audit_entries()[len(before) :] == [
            ("claude_desktop", "ack", message_id, "handled it")
        ]
        assert (await call(session, "check_box", {"include_read": True})) == {
            "messages": []
        }
    conn = db.connect()
    try:
        assert deliveries(conn, message_id)[0][3] == acked_at
        assert "handled it" not in stored_text(conn, "messages", "deliveries")
    finally:
        conn.close()


@pytest.mark.anyio
async def test_secret_note_over_mcp_adds_only_an_ack_rejected_row(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "hi", "parts": [{"text": "x"}]},
        )
    message_id = sent["message_id"]
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        before = audit_entries()
        result = await session.call_tool(
            "ack", {"message_id": message_id, "note": f"see {GITHUB_TOKEN}"}
        )
        assert result.isError
        assert audit_entries()[len(before) :] == [
            ("claude_desktop", "ack_rejected", None, "pattern=github_token")
        ]
        before = audit_entries()
        result = await session.call_tool(
            "ack", {"message_id": message_id, "note": "x" * 501}
        )
        assert result.isError
        assert audit_entries() == before
    conn = db.connect()
    try:
        assert deliveries(conn, message_id)[0][3] is None
        stored = stored_text(conn, "messages", "deliveries", "audit_log")
    finally:
        conn.close()
    assert GITHUB_TOKEN not in stored
