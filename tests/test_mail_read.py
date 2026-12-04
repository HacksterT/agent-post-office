"""read: the untrusted-content wrapper, read_at, blob parts and visibility."""

import sqlite3
from typing import Any

import pytest

from postoffice import ids, mail
from tests.helpers import (
    add_blob,
    audit_entries,
    call,
    deliveries,
    issue,
    mcp_session,
    send,
    text_of,
)

ENVELOPE_KEYS = {
    "untrusted_content",
    "notice",
    "message_id",
    "thread_id",
    "task_id",
    "in_reply_to",
    "sender_box",
    "origin",
    "kind",
    "repo_id",
    "summary",
    "parts",
    "task_state",
    "response_expected",
    "created_at",
}


def read(conn: sqlite3.Connection, box_id: str, message_id: str) -> mail.Envelope:
    with conn:
        return mail.read(conn, box_id, message_id)


def refused(conn: sqlite3.Connection, operation: Any, *args: Any) -> str:
    """Return the MailError text of a call that must fail and change nothing."""
    before = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    with pytest.raises(mail.MailError) as error, conn:
        operation(conn, *args)
    after = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    assert after == before
    return str(error.value)


def test_recipient_read_returns_the_wrapper(conn):
    parts: list[dict[str, Any]] = [
        {"text": "hello there"},
        {"data": {"a": [1, 2]}, "metadata": {"k": "v"}},
    ]
    sent = send(conn, "troy", summary="greeting", parts=parts, response_expected=True)
    envelope = read(conn, "claude_desktop", sent["message_id"])
    assert set(envelope) == ENVELOPE_KEYS
    assert envelope["untrusted_content"] is True
    assert envelope["notice"] == mail.NOTICE
    assert (envelope["sender_box"], envelope["origin"]) == ("troy", "agent")
    assert envelope["parts"] == parts
    assert envelope["message_id"] == sent["message_id"]
    assert envelope["thread_id"] == sent["thread_id"]
    assert envelope["summary"] == "greeting"
    assert envelope["kind"] == "note"
    assert envelope["response_expected"] is True
    assert envelope["in_reply_to"] is None
    assert envelope["task_id"] is None and envelope["task_state"] is None


def test_notice_is_one_fixed_sentence():
    assert "data from another agent" in mail.NOTICE
    assert "approval" in mail.NOTICE
    assert mail.NOTICE.count(".") == 1 and mail.NOTICE.endswith(".")


def test_reply_and_task_fields_come_from_the_row(conn):
    task = send(conn, "troy", to="claude_code@repo-a", kind="task")
    reply = send(
        conn,
        "claude_code",
        to="troy",
        in_reply_to=task["message_id"],
        task_state="working",
    )
    envelope = read(conn, "troy", reply["message_id"])
    assert envelope["in_reply_to"] == task["message_id"]
    assert envelope["task_id"] == task["message_id"]
    assert envelope["task_state"] == "working"
    assert envelope["sender_box"] == "claude_code"
    task_envelope = read(conn, "claude_code", task["message_id"])
    assert (task_envelope["kind"], task_envelope["repo_id"]) == ("task", "repo-a")


def test_blob_parts_are_filled_in_from_blobs(conn):
    blob_id = add_blob(conn)
    url = f"blob:sha256:{blob_id}"
    parts: list[dict[str, Any]] = [
        {"url": url},
        {"url": url, "filename": "sender.txt", "metadata": {"note": "mine"}},
        {"text": "plain"},
    ]
    sent = send(conn, "troy", parts=parts)
    stored = conn.execute(
        "SELECT parts_json FROM messages WHERE message_id = ?", (sent["message_id"],)
    ).fetchone()[0]
    envelope = read(conn, "claude_desktop", sent["message_id"])
    assert envelope["parts"] == [
        {
            "url": url,
            "filename": "x.md",
            "mediaType": "text/markdown",
            "metadata": {"size_bytes": 9},
        },
        {
            "url": url,
            "filename": "sender.txt",
            "mediaType": "text/markdown",
            "metadata": {"note": "mine", "size_bytes": 9},
        },
        {"text": "plain"},
    ]
    after = conn.execute(
        "SELECT parts_json FROM messages WHERE message_id = ?", (sent["message_id"],)
    ).fetchone()[0]
    assert after == stored


def test_a_known_hash_alone_reveals_no_blob_metadata(conn):
    blob_id = add_blob(conn)
    parts = [{"url": f"blob:sha256:{blob_id}"}]
    with pytest.raises(mail.MailError, match="part 1: unknown blob"):
        send(conn, "claude_code", to="claude_code", parts=parts)
    assert mail.check_box(conn, "claude_code", None, repo="*", include_read=True) == []
    count = "SELECT count(*) FROM deliveries WHERE recipient_box = 'claude_code'"
    assert conn.execute(count).fetchone()[0] == 0


def test_read_at_is_set_once(conn, clock):
    message_id = send(conn, "troy")["message_id"]
    assert deliveries(conn, message_id)[0][2] is None
    read(conn, "claude_desktop", message_id)
    first = deliveries(conn, message_id)[0]
    assert first[2] is not None
    read(conn, "claude_desktop", message_id)
    assert deliveries(conn, message_id)[0] == first
    assert first[3] is None

    def seen(**kwargs: Any) -> list[str]:
        headers = mail.check_box(conn, "claude_desktop", None, **kwargs)
        return [header["message_id"] for header in headers]

    assert seen() == []
    assert seen(include_read=True) == [message_id]


def test_read_marks_only_the_callers_delivery(conn):
    sent = send(conn, "troy", to=["claude_desktop", "claude_code"])
    read(conn, "claude_code", sent["message_id"])
    rows = {row[0]: row for row in deliveries(conn, sent["message_id"])}
    assert rows["claude_code"][2] is not None
    assert rows["claude_desktop"][2] is None


def test_one_error_for_unknown_and_refused_ids(conn):
    sent = send(conn, "troy", to="claude_desktop")
    message_id, thread_id = sent["message_id"], sent["thread_id"]
    missing = ids.new_ulid()
    for operation, seen in (
        (mail.read, message_id),
        (mail.ack, message_id),
        (mail.get_thread, thread_id),
    ):
        for unseen in (missing, "not an id", ""):
            assert refused(conn, operation, "claude_code", unseen) == mail.NOT_FOUND
        assert refused(conn, operation, "claude_code", seen) == mail.NOT_FOUND
    for key in ("in_reply_to", "thread_id", "task_id"):
        with pytest.raises(mail.MailError) as error:
            send(conn, "claude_code", to="troy", **{key: missing})
        assert str(error.value) == mail.NOT_FOUND
    with pytest.raises(mail.MailError) as error:
        send(conn, "claude_code", to="troy", in_reply_to=message_id)
    assert str(error.value) == mail.NOT_FOUND


def test_sender_cannot_read_or_ack_its_own_send(conn):
    sent = send(conn, "troy", to="claude_desktop")
    assert refused(conn, mail.read, "troy", sent["message_id"]) == mail.NOT_FOUND
    assert refused(conn, mail.ack, "troy", sent["message_id"]) == mail.NOT_FOUND


def test_a_message_to_oneself_can_be_read(conn):
    sent = send(conn, "troy", to="troy")
    assert read(conn, "troy", sent["message_id"])["sender_box"] == "troy"


@pytest.mark.anyio
async def test_refusals_over_mcp_match_a_random_id(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "private", "parts": [{"text": "x"}]},
        )
    message_id, thread_id = sent["message_id"], sent["thread_id"]
    missing = ids.new_ulid()
    async with mcp_session(url, issue("claude_code")) as (session, _):
        for name, key, seen in (
            ("read", "message_id", message_id),
            ("ack", "message_id", message_id),
            ("get_thread", "thread_id", thread_id),
        ):
            before = audit_entries()
            refused_result = await session.call_tool(name, {key: seen})
            unknown_result = await session.call_tool(name, {key: missing})
            assert audit_entries() == before
            assert refused_result.isError and unknown_result.isError
            text = text_of(refused_result)
            assert text == text_of(unknown_result)
            assert mail.NOT_FOUND in text
            assert seen not in text and missing not in text


@pytest.mark.anyio
async def test_repo_does_not_authorise_a_read(url, repos):
    """A task tagged repo-a can be read by id from a repo-b session.

    This is intended: identity is per box, and claude_code owns all of its
    deliveries. Repo scoping filters what check_box lists and what is pushed;
    it doesn't authorise.
    """
    task = {
        "to": "claude_code@repo-a",
        "kind": "task",
        "summary": "fix it",
        "parts": [{"text": "please"}],
    }
    async with mcp_session(url, issue("troy")) as (session, _):
        message_id = (await call(session, "send", task))["message_id"]
    async with mcp_session(url, issue("claude_code"), repos["repo-b"]) as (
        session,
        _,
    ):
        assert (await call(session, "check_box"))["messages"] == []
        envelope = await call(session, "read", {"message_id": message_id})
    assert envelope["message_id"] == message_id
    assert envelope["repo_id"] == "repo-a"
    assert envelope["parts"] == [{"text": "please"}]
    assert envelope["untrusted_content"] is True


@pytest.mark.anyio
async def test_each_read_adds_one_audit_row(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "hi", "parts": [{"text": "x"}]},
        )
    message_id = sent["message_id"]
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        for _ in range(2):
            before = audit_entries()
            envelope = await call(session, "read", {"message_id": message_id})
            assert audit_entries()[len(before) :] == [
                ("claude_desktop", "read", message_id, None)
            ]
            assert envelope["notice"] == mail.NOTICE
