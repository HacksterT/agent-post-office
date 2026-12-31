import hashlib
import sqlite3
from typing import Any

import pytest

from postoffice import admin, db, mail
from tests.helpers import add_blob, deliveries, send


def rejected(conn: sqlite3.Connection, sender: str = "troy", **kwargs: Any) -> str:
    """Return the MailError text of a send that must fail and write nothing."""
    before = counts(conn)
    with pytest.raises(mail.MailError) as error:
        send(conn, sender, **kwargs)
    assert counts(conn) == before
    return str(error.value)


def counts(conn: sqlite3.Connection) -> list[int]:
    return [
        conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("messages", "deliveries", "audit_log")
    ]


def message(conn: sqlite3.Connection, message_id: str) -> sqlite3.Row:
    conn.row_factory = sqlite3.Row
    try:
        row: sqlite3.Row = conn.execute(
            "SELECT * FROM messages WHERE message_id = ?", (message_id,)
        ).fetchone()
    finally:
        conn.row_factory = None
    return row


def test_sender_is_the_given_box_whatever_the_parts_say(conn):
    parts = [{"text": "hi", "metadata": {"from": "claude_code", "sender_box": "x"}}]
    sent = send(conn, "troy", parts=parts)
    row = message(conn, sent["message_id"])
    assert (row["sender_box"], row["origin"], row["kind"]) == ("troy", "agent", "note")
    assert row["expires_at"] is None
    assert row["created_at"].endswith("Z")
    assert sent["recipients"] == ["claude_desktop"]
    assert deliveries(conn, sent["message_id"]) == [
        ("claude_desktop", None, None, None, None)
    ]


def test_task_to_repo_addressed_box_is_tagged(conn):
    sent = send(conn, "troy", to="claude_code@repo-a", kind="task")
    row = message(conn, sent["message_id"])
    assert row["repo_id"] == "repo-a"
    assert deliveries(conn, sent["message_id"])[0][:2] == ("claude_code", "repo-a")
    assert sent["recipients"] == ["claude_code@repo-a"]

    sent = send(conn, "troy", to="claude_code", repo="repo-b", kind="task")
    assert deliveries(conn, sent["message_id"])[0][:2] == ("claude_code", "repo-b")


def test_repo_tags_only_repo_addressed_boxes(conn):
    sent = send(conn, "troy", to=["claude_code", "claude_desktop"], repo="repo-a")
    assert message(conn, sent["message_id"])["repo_id"] == "repo-a"
    assert [row[:2] for row in deliveries(conn, sent["message_id"])] == [
        ("claude_code", "repo-a"),
        ("claude_desktop", None),
    ]
    assert sent["recipients"] == ["claude_code@repo-a", "claude_desktop"]


def test_repo_addressed_boxes_constant():
    assert frozenset({"claude_code", "grok_build"}) == mail.REPO_ADDRESSED_BOXES


def test_task_to_claude_code_without_repo_is_repo_required(conn):
    before = counts(conn)
    with pytest.raises(mail.RepoRequired) as error:
        send(conn, "troy", to=["claude_desktop", "claude_code"], kind="task")
    assert counts(conn) == before
    assert error.value.box == "claude_code"
    assert error.value.repos == ["repo-a", "repo-b"]
    assert str(error.value).startswith("repo_required:")


def test_task_to_grok_build_without_repo_is_repo_required(conn):
    conn.execute(
        "INSERT INTO boxes (box_id, display_name, notify_kind, active)"
        " VALUES ('grok_build', 'Grok Build', 'none', 1)"
    )
    before = counts(conn)
    with pytest.raises(mail.RepoRequired) as error:
        send(conn, "troy", to="grok_build", kind="task")
    assert counts(conn) == before
    assert error.value.box == "grok_build"
    assert error.value.repos == ["repo-a", "repo-b"]
    assert str(error.value).startswith("repo_required:")


def test_note_to_claude_code_without_repo_is_untagged(conn):
    sent = send(conn, "troy", to="claude_code")
    assert message(conn, sent["message_id"])["repo_id"] is None
    assert deliveries(conn, sent["message_id"])[0][:2] == ("claude_code", None)


def test_task_to_other_box_needs_no_repo(conn):
    sent = send(conn, "troy", to="claude_desktop", kind="task")
    assert message(conn, sent["message_id"])["task_id"] == sent["message_id"]


def test_unknown_and_inactive_boxes_give_the_same_error(conn):
    with conn:
        conn.execute("INSERT INTO boxes (box_id, display_name) VALUES ('old', 'Old')")
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'old'")
    unknown = rejected(conn, to="nobody")
    assert unknown == "unknown box"
    assert rejected(conn, to="old") == unknown
    assert rejected(conn, to="Not A Name!") == unknown
    assert rejected(conn, to=["troy", "nobody"]) == unknown
    assert rejected(conn, to="old@repo-a") == unknown


def test_addressing_errors(conn):
    assert "once" in rejected(conn, to=["troy", "troy"])
    assert "once" in rejected(conn, to=["claude_code", "claude_code@repo-a"])
    assert "conflicting repos" in rejected(conn, to="claude_code@repo-a", repo="repo-b")
    assert "conflicting repos" in rejected(
        conn, to=["claude_code@repo-a", "claude_desktop@repo-b"]
    )
    assert "at least one box" in rejected(conn, to=[])
    secret_name = "private-thing"
    for kwargs in ({"to": f"claude_code@{secret_name}"}, {"repo": secret_name}):
        text = rejected(conn, **kwargs)
        assert text == "unknown repo. Registered repos: repo-a, repo-b"
        assert secret_name not in text


def test_inactive_repo_is_unregistered_until_reactivated(conn):
    tagged = send(conn, "troy", to="claude_code@repo-a", kind="task")["message_id"]
    before = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    with conn:
        admin.deactivate_repo(conn, "repo-a")
    assert mail.list_repos(conn) == [{"repo_id": "repo-b", "description": None}]
    unknown = "unknown repo. Registered repos: repo-b"
    assert rejected(conn, to="claude_code", kind="task", repo="repo-a") == unknown
    assert rejected(conn, to="claude_code@repo-a", kind="task") == unknown
    with pytest.raises(mail.RepoRequired) as error:
        send(conn, "troy", to="claude_code", kind="task")
    assert error.value.repos == ["repo-b"]
    with pytest.raises(mail.MailError) as checked:
        mail.check_box(conn, "claude_code", None, repo="repo-a")
    assert str(checked.value) == unknown
    everything = mail.check_box(conn, "claude_code", None, repo="*")
    assert [header["message_id"] for header in everything] == [tagged]
    assert everything[0]["repo_id"] == "repo-a"
    rows = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    assert rows == before

    with conn:
        admin.reactivate_repo(conn, "repo-a")
    assert [repo["repo_id"] for repo in mail.list_repos(conn)] == ["repo-a", "repo-b"]
    send(conn, "troy", to="claude_code", kind="task", repo="repo-a")
    send(conn, "troy", to="claude_code@repo-a", kind="task")
    with pytest.raises(mail.RepoRequired) as error:
        send(conn, "troy", to="claude_code", kind="task")
    assert error.value.repos == ["repo-a", "repo-b"]
    assert len(mail.check_box(conn, "claude_code", None, repo="repo-a")) == 3
    rows = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    assert rows[0] == before[0]


def test_same_repo_in_to_and_repo_is_fine(conn):
    sent = send(conn, "troy", to="claude_code@repo-a", repo="repo-a", kind="task")
    assert sent["recipients"] == ["claude_code@repo-a"]


def test_secret_in_summary_or_parts_is_rejected(conn):
    token = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"
    header = "-----" + "BEGIN RSA PRIVATE KEY" + "-----"
    pgp = "-----" + "BEGIN PGP PRIVATE KEY" + " BLOCK" + "-----"
    cases: list[tuple[dict[str, Any], str]] = [
        ({"summary": f"token {token}"}, "github_token"),
        ({"parts": [{"text": f"key:\n{header}\nabc"}]}, "private_key"),
        ({"parts": [{"data": {"nested": [token]}}]}, "github_token"),
        ({"parts": [{"text": "x", "metadata": {"k": token}}]}, "github_token"),
        ({"parts": [{"text": f"see\b{token}"}]}, "github_token"),
        ({"parts": [{"text": f"see\f{token}"}]}, "github_token"),
        ({"parts": [{"text": f"see\x00{token}"}]}, "github_token"),
        ({"parts": [{"text": f"key:\n{pgp}\nabc"}]}, "private_key"),
    ]
    for kwargs, pattern in cases:
        before = counts(conn)
        with pytest.raises(mail.SecretFound) as error:
            send(conn, "troy", **kwargs)
        assert counts(conn) == before
        assert error.value.pattern == pattern
        text = str(error.value)
        assert text == f"secret detected ({pattern}): remove it and send again"
        assert token not in text and header not in text and pgp not in text


def test_size_cap(conn):
    def sized(total: int) -> dict[str, Any]:
        summary = "size"
        overhead = len('[{"text":""}]') + len(summary)
        return {"summary": summary, "parts": [{"text": "a" * (total - overhead)}]}

    assert "too large" in rejected(conn, **sized(66560))
    assert "too large" in rejected(conn, **sized(65537))
    send(conn, "troy", **sized(65536))
    sent = send(conn, "troy", **sized(64512))
    row = message(conn, sent["message_id"])
    assert len(row["summary"].encode()) + len(row["parts_json"].encode()) == 64512


def test_size_counts_utf8_bytes(conn):
    summary = "size"
    overhead = len('[{"text":""}]') + len(summary)
    chars = (65536 - overhead) // 2 + 1
    assert "too large" in rejected(conn, summary=summary, parts=[{"text": "é" * chars}])


def test_summary_rules(conn):
    for summary in ("", "x" * 201, "two\nlines", "two\rlines"):
        assert "summary" in rejected(conn, summary=summary)
    send(conn, "troy", summary="x" * 200)


def test_parts_accepted(conn):
    blob_id = add_blob(conn)
    for parts in (
        [{"text": "hi"}],
        [{"data": {"a": 1}}],
        [{"data": None}, {"text": "x", "mediaType": "text/plain", "metadata": {}}],
    ):
        send(conn, "troy", parts=parts)
    file_part = {
        "url": f"blob:sha256:{blob_id}",
        "filename": "x.md",
        "mediaType": "text/markdown",
    }
    sent = send(conn, "troy", to="claude_desktop", parts=[{"text": "x"}, file_part])
    stored = message(conn, sent["message_id"])["parts_json"]
    assert stored == (
        '[{"text":"x"},{"url":"blob:sha256:'
        + blob_id
        + '","filename":"x.md","mediaType":"text/markdown"}]'
    )
    headers = mail.check_box(conn, "claude_desktop", None)
    by_id = {header["message_id"]: header for header in headers}
    assert by_id[sent["message_id"]]["has_files"] is True
    assert sum(header["has_files"] for header in headers) == 1


def test_parts_rejected_with_the_rule(conn):
    unknown_hash = hashlib.sha256(b"never stored").hexdigest()
    cases = [
        ([{"type": "text", "text": "hi"}], "kind or type"),
        ([{"kind": "text", "text": "hi"}], "kind or type"),
        ([{"text": "a", "data": {}}], "exactly one of text, data or url"),
        ([{"mediaType": "text/plain"}], "exactly one of text, data or url"),
        ([{"text": "a", "extra": 1}], "unknown key"),
        ([{"url": "https://example.com"}], "only blob:sha256:"),
        ([{"url": "file:///etc/hosts"}], "only blob:sha256:"),
        ([{"url": "blob:sha256:" + unknown_hash.upper()}], "only blob:sha256:"),
        ([{"url": f"blob:sha256:{unknown_hash}"}], "unknown blob"),
        ([{"text": 5}], "text must be a string"),
        ([{"text": "a", "metadata": "x"}], "metadata must be an object"),
        (["just text"], "must be an object"),
        ([], "non-empty list"),
    ]
    for parts, rule in cases:
        assert rule in rejected(conn, parts=parts), parts


def test_blob_parts_need_a_blob_the_sender_can_see(conn):
    blob_id = add_blob(conn)
    unknown_hash = hashlib.sha256(b"never stored").hexdigest()
    hidden = rejected(conn, "claude_code", parts=[{"url": f"blob:sha256:{blob_id}"}])
    assert hidden == "part 1: unknown blob"
    assert hidden == rejected(
        conn, "claude_code", parts=[{"url": f"blob:sha256:{unknown_hash}"}]
    )


def test_the_uploader_can_attach_its_blob(conn):
    blob_id = add_blob(conn)
    parts = [{"url": f"blob:sha256:{blob_id}"}]
    sent = send(conn, "troy", to="claude_code", parts=parts)
    assert [row[0] for row in deliveries(conn, sent["message_id"])] == ["claude_code"]


def test_a_received_blob_can_be_forwarded(conn):
    blob_id = add_blob(conn)
    parts = [{"url": f"blob:sha256:{blob_id}"}]
    send(conn, "troy", to="claude_code", parts=parts)
    forwarded = send(conn, "claude_code", to="claude_desktop", parts=parts)
    assert [row[0] for row in deliveries(conn, forwarded["message_id"])] == [
        "claude_desktop"
    ]


def test_kinds(conn):
    for kind in ("access_request", "access_result"):
        text = rejected(conn, kind=kind)
        assert text == f"kind {kind} can't be sent: use note, task or admin"
    assert rejected(conn, kind="other") == "kind must be note, task or admin"
    assert mail.SENDABLE_KINDS == ("note", "task", "admin")


def test_admin_mail_carries_no_repo_and_is_untagged(conn):
    sent = send(conn, "troy", to=["claude_code", "claude_desktop"], kind="admin")
    row = message(conn, sent["message_id"])
    assert (row["sender_box"], row["kind"]) == ("troy", "admin")
    assert row["repo_id"] is None
    assert row["task_id"] is None
    assert [row[:2] for row in deliveries(conn, sent["message_id"])] == [
        ("claude_code", None),
        ("claude_desktop", None),
    ]
    assert sent["recipients"] == ["claude_code", "claude_desktop"]

    sent = send(conn, "troy", to="claude_code", kind="admin")
    assert deliveries(conn, sent["message_id"])[0][:2] == ("claude_code", None)


def test_admin_mail_with_a_repo_is_refused(conn):
    refusal = "admin mail is not about a repo; leave repo empty"
    cases: list[dict[str, Any]] = [
        {"repo": "repo-a"},
        {"to": "claude_code", "repo": "repo-a"},
        {"to": "claude_code@repo-a"},
        {"to": ["claude_desktop", "claude_code@repo-a"]},
        {"repo": ""},
        {"to": "claude_code@"},
        {"to": "claude_code@repo-a", "repo": "repo-b"},
        {"repo": "not-registered"},
    ]
    for kwargs in cases:
        assert rejected(conn, kind="admin", **kwargs) == refusal
    assert rejected(conn, kind="admin", to="nobody@repo-a") == "unknown box"


def test_admin_mail_is_scanned(conn):
    token = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"
    before = counts(conn)
    with pytest.raises(mail.SecretFound):
        send(conn, "troy", kind="admin", parts=[{"text": f"token {token}"}])
    assert counts(conn) == before


def test_broadcast_is_one_message_and_three_deliveries(conn):
    before = counts(conn)
    sent = send(conn, "troy", to=["claude_code", "claude_desktop", "troy"])
    after = counts(conn)
    assert (after[0] - before[0], after[1] - before[1]) == (1, 3)
    assert sent["recipients"] == ["claude_code", "claude_desktop", "troy"]
    assert [row[0] for row in deliveries(conn, sent["message_id"])] == [
        "claude_code",
        "claude_desktop",
        "troy",
    ]


def test_reply_keeps_the_thread(conn):
    original = send(conn, "troy", to="claude_desktop")
    reply = send(conn, "claude_desktop", to="troy", in_reply_to=original["message_id"])
    assert reply["thread_id"] == original["thread_id"]
    row = message(conn, reply["message_id"])
    assert row["in_reply_to"] == original["message_id"]
    assert row["task_id"] is None
    again = send(conn, "troy", to="claude_desktop", thread_id=original["thread_id"])
    assert again["thread_id"] == original["thread_id"]
    fresh = send(conn, "troy")
    assert fresh["thread_id"] not in (original["thread_id"], fresh["message_id"])


def test_reply_with_mismatched_thread_is_an_error(conn):
    first = send(conn, "troy")
    second = send(conn, "troy")
    text = rejected(
        conn, in_reply_to=first["message_id"], thread_id=second["thread_id"]
    )
    assert "thread" in text


def test_unseen_ids_give_the_not_found_error(conn):
    private = send(conn, "troy", to="claude_desktop", kind="task")
    missing = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    for key, seen, unknown in (
        ("in_reply_to", private["message_id"], missing),
        ("thread_id", private["thread_id"], missing),
        ("task_id", private["message_id"], missing),
    ):
        unseen = rejected(conn, "claude_code", to="troy", **{key: seen})
        assert unseen == rejected(conn, "claude_code", to="troy", **{key: unknown})
        assert unseen == "message not found"


def test_seen_means_sent_or_delivered_in_any_state(conn):
    original = send(conn, "troy", to="claude_code@repo-a", kind="task")
    with conn:
        conn.execute(
            "UPDATE deliveries SET read_at = 'x', acked_at = 'y' WHERE message_id = ?",
            (original["message_id"],),
        )
    reply = send(conn, "claude_code", to="troy", in_reply_to=original["message_id"])
    assert reply["thread_id"] == original["thread_id"]
    send(conn, "troy", to="claude_desktop", in_reply_to=original["message_id"])


def test_task_ids(conn):
    task = send(conn, "troy", to="claude_code@repo-a", kind="task")
    assert message(conn, task["message_id"])["task_id"] == task["message_id"]

    done = send(
        conn,
        "claude_code",
        to="troy",
        in_reply_to=task["message_id"],
        task_state="completed",
    )
    row = message(conn, done["message_id"])
    assert (row["task_id"], row["task_state"]) == (task["message_id"], "completed")

    waiting = send(
        conn,
        "claude_code",
        to="troy",
        in_reply_to=task["message_id"],
        task_state="auth_required",
    )
    assert message(conn, waiting["message_id"])["task_state"] == "auth_required"

    update = send(
        conn,
        "claude_code",
        to="troy",
        task_id=task["message_id"],
        task_state="working",
    )
    assert message(conn, update["message_id"])["task_id"] == task["message_id"]

    note = send(conn, "troy", to="claude_desktop")
    assert "task_state needs a task" in rejected(conn, task_state="working")
    assert "task_state needs a task" in rejected(
        conn, in_reply_to=note["message_id"], task_state="working"
    )
    assert "task_id" in rejected(
        conn, to="claude_desktop", kind="task", task_id=task["message_id"]
    )
    assert rejected(conn, task_id=note["message_id"]) == "message not found"
    assert "task_state must be one of" in rejected(
        conn, in_reply_to=task["message_id"], task_state="done"
    )


def test_response_expected_is_stored(conn):
    sent = send(conn, "troy", response_expected=True)
    assert message(conn, sent["message_id"])["response_expected"] == 1
    headers = mail.check_box(conn, "claude_desktop", None)
    assert headers[0]["response_expected"] is True
    send(conn, "troy", response_expected=False)
    send(conn, "troy")
    values = [
        h["response_expected"] for h in mail.check_box(conn, "claude_desktop", None)
    ]
    assert values == [None, False, True]


HEADER_FIELDS = {
    "message_id",
    "thread_id",
    "task_id",
    "sender_box",
    "origin",
    "kind",
    "repo_id",
    "recipient_repo",
    "summary",
    "created_at",
    "read_at",
    "response_expected",
    "task_state",
    "has_files",
}


def test_check_box_headers_never_hold_parts(conn):
    send(conn, "troy", to="claude_code", parts=[{"text": "body-marker"}])
    send(conn, "troy", to="claude_code@repo-a", kind="task")
    for kwargs in (
        {},
        {"repo": "*"},
        {"repo": "repo-a"},
        {"include_read": True},
        {"limit": 1},
        {"limit": 500},
    ):
        headers = mail.check_box(conn, "claude_code", "repo-a", **kwargs)
        assert headers
        for header in headers:
            assert set(header) == HEADER_FIELDS
            assert "body-marker" not in repr(header)


def test_check_box_repo_filter(conn):
    tagged = send(conn, "troy", to="claude_code@repo-a", kind="task")["message_id"]
    untagged = send(conn, "troy", to="claude_code")["message_id"]

    def seen(current: str | None, **kwargs: Any) -> set[str]:
        headers = mail.check_box(conn, "claude_code", current, **kwargs)
        return {header["message_id"] for header in headers}

    assert seen("repo-a") == {tagged, untagged}
    assert seen("repo-b") == {untagged}
    assert seen("repo-b", repo="repo-b") == {untagged}
    assert seen("repo-b", repo="repo-a") == {tagged, untagged}
    assert seen("repo-b", repo="*") == {tagged, untagged}
    assert seen(None) == {untagged}
    assert seen(None, repo="*") == {tagged, untagged}
    assert seen("repo-a", repo="*") == seen("repo-a")
    assert mail.check_box(conn, "claude_desktop", "repo-a", repo="*") == []
    with pytest.raises(mail.MailError) as error:
        mail.check_box(conn, "claude_code", None, repo="nope")
    assert str(error.value) == "unknown repo. Registered repos: repo-a, repo-b"


def test_check_box_limit_and_order(conn):
    ids_sent = [send(conn, "troy", summary=f"m{i}")["message_id"] for i in range(3)]
    headers = mail.check_box(conn, "claude_desktop", None, limit=2)
    assert [h["message_id"] for h in headers] == [ids_sent[2], ids_sent[1]]
    with pytest.raises(mail.MailError, match="limit"):
        mail.check_box(conn, "claude_desktop", None, limit=0)


def test_check_box_caps_limit_at_100(conn):
    for i in range(101):
        send(conn, "troy", summary=f"m{i}")
    assert len(mail.check_box(conn, "claude_desktop", None, limit=500)) == 100
    assert len(mail.check_box(conn, "claude_desktop", None)) == 20


def test_check_box_read_and_acked(conn):
    read = send(conn, "troy", summary="read")["message_id"]
    acked = send(conn, "troy", summary="acked")["message_id"]
    pending = send(conn, "troy", summary="pending")["message_id"]
    with conn:
        conn.execute(
            "UPDATE deliveries SET read_at = ? WHERE message_id = ?",
            (db.utc_now(), read),
        )
        conn.execute(
            "UPDATE deliveries SET read_at = ?, acked_at = ? WHERE message_id = ?",
            (db.utc_now(), db.utc_now(), acked),
        )

    def seen(**kwargs: Any) -> list[str]:
        return [
            h["message_id"]
            for h in mail.check_box(conn, "claude_desktop", None, **kwargs)
        ]

    assert seen() == [pending]
    assert seen(include_read=True) == [pending, read]
    assert seen(include_read=True, repo="*") == [pending, read]
    before = conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall()
    seen(include_read=True)
    assert conn.execute("SELECT * FROM deliveries ORDER BY message_id").fetchall() == (
        before
    )
