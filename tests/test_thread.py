"""get_thread: bounds, order, visibility, no side effects, and end to end."""

import sqlite3
from typing import Any

import pytest

from postoffice import ids, mail
from tests.helpers import audit_entries, call, issue, mcp_session, send


def thread(
    conn: sqlite3.Connection, box_id: str, thread_id: str, **kwargs: Any
) -> list[str]:
    with conn:
        envelopes = mail.get_thread(conn, box_id, thread_id, **kwargs)
    for envelope in envelopes:
        assert envelope["untrusted_content"] is True
        assert envelope["notice"] == mail.NOTICE
    return [envelope["message_id"] for envelope in envelopes]


def conversation(conn: sqlite3.Connection, length: int) -> tuple[str, list[str]]:
    """Send `length` messages between troy and claude_desktop in one thread."""
    first = send(conn, "troy", summary="m0")
    sent = [first["message_id"]]
    for number in range(1, length):
        sender, to = (
            ("claude_desktop", "troy") if number % 2 else ("troy", "claude_desktop")
        )
        reply = send(conn, sender, to=to, summary=f"m{number}", in_reply_to=sent[-1])
        sent.append(reply["message_id"])
    return first["thread_id"], sent


def test_default_returns_the_last_two_oldest_first(conn):
    thread_id, sent = conversation(conn, 5)
    assert thread(conn, "troy", thread_id) == sent[-2:]
    assert thread(conn, "claude_desktop", thread_id) == sent[-2:]
    assert thread(conn, "troy", thread_id, last_n=5) == sent
    assert thread(conn, "troy", thread_id, last_n=3) == sent[-3:]


def test_last_n_is_capped_at_20(conn):
    thread_id, sent = conversation(conn, 23)
    assert mail.THREAD_MAX_LAST_N == 20
    assert thread(conn, "troy", thread_id, last_n=50) == sent[-20:]
    assert thread(conn, "troy", thread_id, last_n=20) == sent[-20:]


def test_last_n_below_one_is_an_error(conn):
    thread_id, _ = conversation(conn, 2)
    for last_n in (0, -1):
        with pytest.raises(mail.MailError) as error:
            mail.get_thread(conn, "troy", thread_id, last_n)
        assert "last_n" in str(error.value)


def test_order_is_created_at_then_message_id(conn):
    thread_id, sent = conversation(conn, 3)
    with conn:
        conn.execute(
            "UPDATE messages SET created_at = '2026-01-01T00:00:00.000Z'"
            " WHERE thread_id = ?",
            (thread_id,),
        )
        conn.execute(
            "UPDATE messages SET created_at = '2025-01-01T00:00:00.000Z'"
            " WHERE message_id = ?",
            (sent[2],),
        )
    assert thread(conn, "troy", thread_id, last_n=3) == [sent[2], sent[0], sent[1]]


def test_only_messages_the_caller_sent_or_received(conn):
    to_code = send(conn, "troy", to="claude_code")
    thread_id = to_code["thread_id"]
    between_others = send(conn, "troy", to="claude_desktop", thread_id=thread_id)
    from_code = send(conn, "claude_code", to="troy", in_reply_to=to_code["message_id"])
    assert thread(conn, "claude_code", thread_id, last_n=20) == [
        to_code["message_id"],
        from_code["message_id"],
    ]
    assert thread(conn, "claude_desktop", thread_id, last_n=20) == [
        between_others["message_id"]
    ]
    assert len(thread(conn, "troy", thread_id, last_n=20)) == 3


def test_invisible_thread_is_the_same_as_an_unknown_one(conn):
    private = send(conn, "troy", to="claude_desktop")
    errors = []
    for thread_id in (private["thread_id"], ids.new_ulid()):
        with pytest.raises(mail.MailError) as error:
            mail.get_thread(conn, "claude_code", thread_id)
        errors.append(str(error.value))
    assert errors == [mail.NOT_FOUND, mail.NOT_FOUND]


def test_sender_sees_its_own_send(conn):
    sent = send(conn, "troy", to="claude_desktop")
    assert thread(conn, "troy", sent["thread_id"]) == [sent["message_id"]]


def test_get_thread_changes_no_delivery(conn):
    thread_id, sent = conversation(conn, 4)
    with conn:
        mail.read(conn, "claude_desktop", sent[0])
        mail.ack(conn, "troy", sent[1])
    before = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    for box_id in ("troy", "claude_desktop"):
        thread(conn, box_id, thread_id, last_n=20)
    after = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    assert after == before


@pytest.mark.anyio
async def test_get_thread_adds_one_audit_row(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "hi", "parts": [{"text": "x"}]},
        )
        thread_id = sent["thread_id"]
        before = audit_entries()
        result = await call(session, "get_thread", {"thread_id": thread_id})
        assert audit_entries()[len(before) :] == [
            ("troy", "get_thread", None, f"thread={thread_id}")
        ]
        assert [m["message_id"] for m in result["messages"]] == [sent["message_id"]]
        before = audit_entries()
        failed = await session.call_tool(
            "get_thread", {"thread_id": thread_id, "last_n": 0}
        )
        assert failed.isError
        assert audit_entries() == before


@pytest.mark.anyio
async def test_end_to_end_conversation(url):
    troy = issue("troy")
    desktop = issue("claude_desktop")
    async with mcp_session(url, troy) as (session, _):
        original = await call(
            session,
            "send",
            {
                "to": "claude_desktop",
                "summary": "question",
                "parts": [{"text": "what's the status?"}],
                "response_expected": True,
            },
        )
    original_id = original["message_id"]

    async with mcp_session(url, desktop) as (session, _):
        [header] = (await call(session, "check_box"))["messages"]
        assert header["message_id"] == original_id
        envelope = await call(session, "read", {"message_id": original_id})
        assert envelope["parts"] == [{"text": "what's the status?"}]
        assert envelope["untrusted_content"] is True
        reply = await call(
            session,
            "send",
            {
                "to": "troy",
                "summary": "answer",
                "parts": [{"text": "all green"}],
                "in_reply_to": original_id,
            },
        )
        assert reply["thread_id"] == original["thread_id"]
        assert await call(session, "ack", {"message_id": original_id}) == {"ok": True}
        assert (await call(session, "check_box", {"include_read": True})) == {
            "messages": []
        }

    async with mcp_session(url, troy) as (session, _):
        [header] = (await call(session, "check_box"))["messages"]
        assert header["message_id"] == reply["message_id"]
        result = await call(
            session,
            "get_thread",
            {"thread_id": original["thread_id"], "last_n": 20},
        )
    messages = result["messages"]
    assert [m["message_id"] for m in messages] == [original_id, reply["message_id"]]
    assert [m["sender_box"] for m in messages] == ["troy", "claude_desktop"]
    assert messages[1]["in_reply_to"] == original_id
    assert all(m["notice"] == mail.NOTICE for m in messages)
