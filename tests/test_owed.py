"""Owed replies: letters that asked for a reply the recipient has not sent.

Ack keeps its meaning; owed is derived at read time from the thread.
"""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from postoffice import db, glance, mail, window
from tests.helpers import call, issue, mcp_session, send

PORT = 7312
KEY = "test-launch-key"
BASE = f"http://127.0.0.1:{PORT}"
LETTER_AT = "2026-12-04T12:00:00.000Z"


def ask(conn: sqlite3.Connection, sender: str = "troy", **kwargs: Any) -> str:
    """Send a letter that asks for a reply; return its message id."""
    kwargs.setdefault("response_expected", True)
    message_id: str = send(conn, sender, **kwargs)["message_id"]
    return message_id


def owed_ids(conn: sqlite3.Connection, box_id: str | None = None) -> list[str]:
    return [owed["message_id"] for owed in mail.owed(conn, box_id)]


def owed_pairs(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    return [(owed["message_id"], owed["debtor_box"]) for owed in mail.owed(conn)]


def checked(conn: sqlite3.Connection, box_id: str, **kwargs: Any) -> list[str]:
    headers = mail.check_box(conn, box_id, None, owed=True, **kwargs)
    return [header["message_id"] for header in headers]


def screen(conn: sqlite3.Connection, message_id: str, status: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status, rules) VALUES (?, ?, '[]')",
            (message_id, status),
        )


def add_grok(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("INSERT INTO boxes (box_id, display_name) VALUES ('grok', 'Grok')")


def at(monkeypatch: pytest.MonkeyPatch, now: str) -> None:
    monkeypatch.setattr(db, "utc_now", lambda: now)


def test_an_acked_letter_with_no_reply_stays_owed(conn, clock):
    letter = ask(conn)
    assert owed_ids(conn, "claude_desktop") == [letter]
    with conn:
        mail.read(conn, "claude_desktop", letter)
        mail.ack(conn, "claude_desktop", letter)
    assert mail.check_box(conn, "claude_desktop", None, include_read=True) == []
    assert owed_ids(conn, "claude_desktop") == [letter]
    assert checked(conn, "claude_desktop") == [letter]
    assert mail.owes(conn, "claude_desktop", letter)


def test_a_reply_with_in_reply_to_clears_it(conn, clock):
    letter = ask(conn)
    send(conn, "claude_desktop", to="troy", in_reply_to=letter, summary="done")
    assert owed_ids(conn) == []
    assert checked(conn, "claude_desktop") == []
    assert not mail.owes(conn, "claude_desktop", letter)


def test_a_later_message_in_the_thread_without_in_reply_to_clears_it(conn, clock):
    sent = send(conn, "troy", response_expected=True)
    send(conn, "claude_desktop", to="troy", thread_id=sent["thread_id"], summary="ok")
    assert owed_ids(conn) == []


def test_a_message_in_another_thread_does_not_clear_it(conn, clock):
    letter = ask(conn)
    send(conn, "claude_desktop", to="troy", summary="unrelated")
    assert owed_ids(conn) == [letter]


def test_the_senders_own_follow_up_does_not_clear_it(conn, clock):
    sent = send(conn, "troy", response_expected=True)
    send(conn, "troy", thread_id=sent["thread_id"], summary="any news?")
    assert owed_ids(conn) == [sent["message_id"]]


def test_an_earlier_message_from_the_recipient_does_not_clear_it(conn, clock):
    first = send(conn, "claude_desktop", to="troy", summary="question")
    asked = send(
        conn,
        "troy",
        in_reply_to=first["message_id"],
        response_expected=True,
        summary="answer me",
    )
    assert owed_ids(conn) == [asked["message_id"]]


def test_a_reply_in_the_same_instant_clears_it(conn, monkeypatch):
    """Two sends at one created_at are ordered by their ULIDs."""
    at(monkeypatch, LETTER_AT)
    letter = ask(conn)
    send(conn, "claude_desktop", to="troy", in_reply_to=letter, summary="done")
    assert owed_ids(conn) == []


def test_each_recipient_owes_its_own_copy(conn, clock):
    add_grok(conn)
    letter = ask(conn, to=["claude_desktop", "grok"])
    assert owed_pairs(conn) == [(letter, "claude_desktop"), (letter, "grok")]
    send(conn, "grok", to="troy", in_reply_to=letter, summary="grok's answer")
    assert owed_pairs(conn) == [(letter, "claude_desktop")]
    assert checked(conn, "grok") == []
    assert checked(conn, "claude_desktop") == [letter]


@pytest.mark.parametrize("expected", [None, False])
def test_a_letter_that_asked_for_no_reply_is_never_owed(conn, clock, expected):
    ask(conn, response_expected=expected)
    assert owed_ids(conn) == []
    assert checked(conn, "claude_desktop") == []


@pytest.mark.parametrize("status", ["certified", "rejected"])
def test_held_letters_are_never_owed(conn, clock, status):
    letter = ask(conn)
    screen(conn, letter, status)
    assert owed_ids(conn) == []
    assert checked(conn, "claude_desktop") == []
    assert not mail.owes(conn, "claude_desktop", letter)


@pytest.mark.parametrize("status", ["certified", "rejected"])
def test_a_held_reply_does_not_clear_it(conn, clock, status):
    letter = ask(conn)
    reply = send(conn, "claude_desktop", to="troy", in_reply_to=letter, summary="r")
    screen(conn, reply["message_id"], status)
    assert owed_ids(conn) == [letter]


def test_a_released_reply_clears_it(conn, clock):
    letter = ask(conn)
    reply = send(conn, "claude_desktop", to="troy", in_reply_to=letter, summary="r")
    screen(conn, reply["message_id"], "released")
    assert owed_ids(conn) == []


@pytest.mark.parametrize("status", ["released", "clear", "flagged", "queued"])
def test_other_screenings_are_owed(conn, clock, status):
    letter = ask(conn)
    screen(conn, letter, status)
    assert owed_ids(conn) == [letter]


def test_owed_lists_oldest_first_with_headers_debtor_and_age(conn, monkeypatch):
    at(monkeypatch, "2026-12-04T10:00:00.000Z")
    old = ask(conn, summary="old", to="claude_desktop@repo-a")
    at(monkeypatch, "2026-12-04T11:00:00.000Z")
    new = ask(conn, summary="new", to="claude_code")
    found = mail.owed(conn, now=LETTER_AT)
    assert [owed["message_id"] for owed in found] == [old, new]
    first = found[0]
    assert first == {
        "message_id": old,
        "thread_id": first["thread_id"],
        "sender_box": "troy",
        "debtor_box": "claude_desktop",
        "recipient_repo": None,
        "kind": "note",
        "repo_id": "repo-a",
        "summary": "old",
        "created_at": "2026-12-04T10:00:00.000Z",
        "read_at": None,
        "acked_at": None,
        "age_seconds": 7200,
        "overdue": False,
    }
    assert found[1]["debtor_box"] == "claude_code"
    assert found[1]["age_seconds"] == 3600
    assert owed_ids(conn, "claude_code") == [new]


def test_overdue_starts_after_4_hours(conn, monkeypatch):
    assert mail.OWED_OVERDUE_HOURS == 4
    at(monkeypatch, LETTER_AT)
    ask(conn)

    def overdue(now: str) -> bool:
        [owed] = mail.owed(conn, now=now)
        return owed["overdue"]

    assert not overdue("2026-12-04T15:59:59.999Z")
    assert not overdue("2026-12-04T16:00:00.000Z")
    assert overdue("2026-12-04T16:00:00.001Z")
    at(monkeypatch, "2026-12-04T16:00:00.001Z")
    assert mail.owed(conn)[0]["overdue"]


def test_check_box_owed_keeps_the_repo_rule_and_limit(conn, clock):
    untagged = ask(conn, to="claude_code", summary="untagged")
    tagged = ask(conn, to="claude_code@repo-a", summary="tagged")
    other = ask(conn, to="claude_code@repo-b", summary="other repo")
    assert checked(conn, "claude_code") == [untagged]
    assert [
        header["message_id"]
        for header in mail.check_box(conn, "claude_code", "repo-a", owed=True)
    ] == [tagged, untagged]
    assert checked(conn, "claude_code", repo="*") == [other, tagged, untagged]
    assert checked(conn, "claude_code", repo="*", limit=1) == [other]


def test_check_box_owed_lists_read_letters_too(conn, clock):
    letter = ask(conn)
    with conn:
        mail.read(conn, "claude_desktop", letter)
    assert checked(conn, "claude_desktop") == [letter]
    assert checked(conn, "claude_desktop", include_read=True) == [letter]


def test_ack_is_unchanged_by_owed(conn, clock):
    letter = ask(conn)
    with conn:
        mail.ack(conn, "claude_desktop", letter)
        mail.ack(conn, "claude_desktop", letter)
    row = conn.execute(
        "SELECT acked_at FROM deliveries WHERE message_id = ?", (letter,)
    ).fetchone()
    assert row[0] is not None
    assert owed_ids(conn) == [letter]


def test_the_thread_index_exists(conn):
    columns = [
        row[2]
        for row in conn.execute("PRAGMA index_info(messages_thread_id)").fetchall()
    ]
    assert columns == ["thread_id", "sender_box", "created_at"]


# --- the tools ---------------------------------------------------------------


@pytest.mark.anyio
async def test_ack_says_reply_owed_until_the_reply_is_sent(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        asked = await call(
            session,
            "send",
            {
                "to": "claude_desktop",
                "summary": "please answer",
                "parts": [{"text": "x"}],
                "response_expected": True,
            },
        )
        plain = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "fyi", "parts": [{"text": "x"}]},
        )
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        asked_id = asked["message_id"]
        result = await session.call_tool("ack", {"message_id": asked_id})
        assert result.structuredContent == {"ok": True, "reply_owed": True}
        assert '"reply_owed": true' in result.content[0].text  # type: ignore[union-attr]
        plain_result = await session.call_tool(
            "ack", {"message_id": plain["message_id"]}
        )
        assert plain_result.structuredContent == {"ok": True}
        assert "reply_owed" not in plain_result.content[0].text  # type: ignore[union-attr]

        listed = await call(session, "check_box", {"owed": True})
        assert [message["message_id"] for message in listed["messages"]] == [asked_id]
        assert await call(session, "check_box", {}) == {"messages": []}

        await call(
            session,
            "send",
            {
                "to": "troy",
                "summary": "answered",
                "parts": [{"text": "y"}],
                "in_reply_to": asked_id,
            },
        )
        assert await call(session, "ack", {"message_id": asked_id}) == {"ok": True}
        assert await call(session, "check_box", {"owed": True}) == {"messages": []}


# --- glance and the window ---------------------------------------------------


def window_client(home: Path) -> TestClient:
    return TestClient(
        window.build_window_app(home, KEY, PORT), base_url=BASE, follow_redirects=False
    )


def admit(client: TestClient) -> None:
    admitted = client.get("/", params={"key": KEY})
    assert admitted.status_code == 303
    client.cookies.set("po_window", admitted.cookies["po_window"])


def counts(home: Path) -> dict[str, Any]:
    with closing(window.read_only(home)) as connection:
        return glance.counts(connection)


def test_glance_counts_overdue_owed_replies_but_troys(
    conn, postoffice_home, monkeypatch
):
    add_grok(conn)
    at(monkeypatch, "2026-12-04T06:00:00.000Z")
    old = ask(conn, to=["claude_desktop", "grok"], summary="old ask")
    ask(conn, sender="claude_code", to="troy", summary="troy owes this")
    ask(conn, to="grok", summary="second old ask")
    at(monkeypatch, "2026-12-04T11:00:00.000Z")
    ask(conn, to="claude_desktop", summary="recent ask")
    send(conn, "claude_desktop", to="troy", in_reply_to=old, summary="answered")
    with conn:
        conn.execute("UPDATE deliveries SET acked_at = ?", (LETTER_AT,))
    at(monkeypatch, LETTER_AT)

    found = counts(postoffice_home)
    assert list(found) == [
        "in_line",
        "flagged",
        "to_sign",
        "owed",
        "to_answer",
        "boxes",
    ]
    assert found["owed"] == 2
    assert found["to_answer"] == 1
    boxes = {box["box_id"]: box for box in found["boxes"]}
    assert list(found["boxes"][0]) == [
        "box_id",
        "display_name",
        "unopened",
        "count",
        "owed",
    ]
    assert {box_id: box["owed"] for box_id, box in boxes.items()} == {
        "claude_code": 0,
        "claude_desktop": 0,
        "grok": 2,
    }

    with window_client(postoffice_home) as client:
        admit(client)
        assert client.get("/api/owed").json() == {
            "owed": 2,
            "boxes": {"grok": 2},
            "to_answer": 1,
        }
        rows = client.get("/api/mail").json()
    owed_rows = {
        (row["summary"], row["recipient_box"]) for row in rows if row["owed"] is True
    }
    assert owed_rows == {
        ("old ask", "grok"),
        ("second old ask", "grok"),
        ("troy owes this", "troy"),
        ("recent ask", "claude_desktop"),
    }
    assert all(type(row["owed"]) is bool for row in rows)


def test_inactive_boxes_owe_nothing_on_the_counter(conn, postoffice_home, monkeypatch):
    add_grok(conn)
    at(monkeypatch, "2026-12-04T06:00:00.000Z")
    ask(conn, to="grok")
    with conn:
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'grok'")
    at(monkeypatch, LETTER_AT)
    assert counts(postoffice_home)["owed"] == 0
    with window_client(postoffice_home) as client:
        admit(client)
        assert client.get("/api/owed").json() == {
            "owed": 0,
            "boxes": {},
            "to_answer": 0,
        }


def test_api_owed_needs_the_session(postoffice_home, conn):
    with window_client(postoffice_home) as client:
        assert client.get("/api/owed").status_code == 401


# --- needs troy: letters waiting on troy's answer -----------------------------


def test_to_answer_counts_troys_owed_letters_at_any_age(
    conn, postoffice_home, monkeypatch
):
    add_grok(conn)
    at(monkeypatch, "2026-12-04T06:00:00.000Z")
    old = ask(conn, sender="grok", to="troy", summary="old decision")
    at(monkeypatch, "2026-12-04T11:59:00.000Z")
    ask(conn, sender="claude_code", to="troy", summary="fresh decision")
    send(conn, "grok", to="troy", summary="no answer wanted")
    send(conn, "grok", to="troy", summary="not wanted", response_expected=False)
    ask(conn, sender="grok", to="claude_desktop", summary="not troy's")
    with conn:
        conn.execute(
            "UPDATE deliveries SET acked_at = ? WHERE message_id = ?", (LETTER_AT, old)
        )
    at(monkeypatch, LETTER_AT)

    summary = window.owed_summary(conn)
    assert summary.to_answer == 2
    # Only the old one is overdue; troy's overdue count is not in `owed`.
    assert summary.overdue == {"troy": 1}
    found = counts(postoffice_home)
    assert found["to_answer"] == 2
    assert found["owed"] == 0
    with window_client(postoffice_home) as client:
        admit(client)
        assert client.get("/api/owed").json() == {
            "owed": 0,
            "boxes": {},
            "to_answer": 2,
        }


def test_troys_reply_clears_to_answer(conn, postoffice_home, clock):
    asked = ask(conn, sender="claude_code", to="troy", summary="decide")
    assert counts(postoffice_home)["to_answer"] == 1
    send(conn, "troy", to="claude_code", in_reply_to=asked, summary="decided")
    assert counts(postoffice_home)["to_answer"] == 0


def test_to_answer_is_zero_while_troy_is_inactive(conn, postoffice_home, clock):
    ask(conn, sender="claude_code", to="troy")
    with conn:
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'troy'")
    assert counts(postoffice_home)["to_answer"] == 0
    assert window.owed_summary(conn).to_answer == 0


def test_api_mail_rows_carry_response_expected(conn, postoffice_home, clock):
    ask(conn, sender="claude_code", to="troy", summary="wanted")
    send(conn, "claude_code", to="troy", summary="unset")
    send(conn, "claude_code", to="troy", summary="unwanted", response_expected=False)
    answered = ask(conn, sender="claude_code", to="troy", summary="answered")
    send(conn, "troy", to="claude_code", in_reply_to=answered, summary="reply")
    with window_client(postoffice_home) as client:
        admit(client)
        rows = client.get("/api/mail").json()
    found = {
        row["summary"]: (row["response_expected"], row["owed"])
        for row in rows
        if row["recipient_box"] == "troy"
    }
    assert found == {
        "wanted": (True, True),
        "unset": (None, False),
        "unwanted": (False, False),
        "answered": (True, False),
    }
