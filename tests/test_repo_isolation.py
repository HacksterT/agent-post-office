"""Sender stamping and repo isolation, end to end through the MCP client."""

from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession
from mcp.types import CallToolResult

from postoffice import db
from tests.helpers import add_repo, audit_rows, call, execute, issue, mcp_session

REPO_HEADER = "X-PostOffice-Repo-Path"


@pytest.fixture
def repos(tmp_path: Path) -> dict[str, dict[str, str]]:
    """Register repo-a and repo-b; return the session headers selecting each."""
    headers = {}
    for repo_id in ("repo-b", "repo-a"):
        checkout = tmp_path / "checkouts" / repo_id
        checkout.mkdir(parents=True)
        add_repo(repo_id, checkout)
        headers[repo_id] = {REPO_HEADER: str(checkout)}
    return headers


def rows(sql: str) -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def counts() -> tuple[int, int, int]:
    return (
        rows("SELECT count(*) FROM messages")[0][0],
        rows("SELECT count(*) FROM deliveries")[0][0],
        rows("SELECT count(*) FROM audit_log")[0][0],
    )


def text_of(result: CallToolResult) -> str:
    [block] = result.content
    assert block.type == "text"
    return block.text


async def inbox(session: ClientSession, **arguments: Any) -> list[str]:
    headers = (await call(session, "check_box", arguments))["messages"]
    return [header["message_id"] for header in headers]


@pytest.mark.anyio
async def test_sender_is_stamped_from_the_token(url):
    arguments = {
        "to": "claude_desktop",
        "summary": "hi",
        "parts": [
            {"text": "hi", "metadata": {"from": "claude_code", "sender_box": "x"}}
        ],
        "from": "claude_code",
        "sender_box": "claude_code",
    }
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(session, "send", arguments)
    assert sent["recipients"] == ["claude_desktop"]
    assert rows("SELECT message_id, sender_box, origin FROM messages") == [
        (sent["message_id"], "troy", "agent")
    ]


@pytest.mark.anyio
async def test_repo_task_is_seen_only_in_its_repo(url, repos):
    task = {
        "to": "claude_code@repo-a",
        "kind": "task",
        "summary": "fix it",
        "parts": [{"text": "please"}],
    }
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(session, "send", task)
    message_id = sent["message_id"]
    assert sent["recipients"] == ["claude_code@repo-a"]

    token = issue("claude_code")
    async with mcp_session(url, token, repos["repo-a"]) as (session, _):
        assert await inbox(session) == [message_id]
        [header] = (await call(session, "check_box", {}))["messages"]
        assert header["recipient_repo"] == "repo-a"
        assert header["task_id"] == message_id
    async with mcp_session(url, token, repos["repo-b"]) as (session, _):
        assert await inbox(session) == []
        assert await inbox(session, repo="repo-b") == []
        assert await inbox(session, repo="*") == [message_id]
    async with mcp_session(url, token) as (session, _):
        assert await inbox(session) == []


@pytest.mark.anyio
async def test_untagged_note_is_seen_in_every_repo(url, repos):
    note = {"to": "claude_code", "summary": "fyi", "parts": [{"text": "x"}]}
    async with mcp_session(url, issue("troy")) as (session, _):
        message_id = (await call(session, "send", note))["message_id"]

    token = issue("claude_code")
    no_repo: dict[str, str] = {}
    for headers in (repos["repo-a"], repos["repo-b"], no_repo):
        async with mcp_session(url, token, headers) as (session, _):
            [header] = (await call(session, "check_box", {}))["messages"]
        assert header["message_id"] == message_id
        assert header["recipient_repo"] is None


@pytest.mark.anyio
async def test_task_without_repo_is_repo_required(url, repos):
    task = {
        "to": "claude_code",
        "kind": "task",
        "summary": "fix it",
        "parts": [{"text": "please"}],
    }
    async with mcp_session(url, issue("troy")) as (session, _):
        before = counts()
        result = await session.call_tool("send", task)
        assert counts() == before
        assert result.isError
        text = text_of(result)
        assert text.startswith("repo_required:")
        assert "repo-a" in text and "repo-b" in text
        assert result.structuredContent == {
            "error": "repo_required",
            "box": "claude_code",
            "repos": ["repo-a", "repo-b"],
        }

        sent = await call(session, "send", {**task, "kind": "note"})
    assert rows("SELECT recipient_box, recipient_repo FROM deliveries") == [
        ("claude_code", None)
    ]
    assert sent["recipients"] == ["claude_code"]


@pytest.mark.anyio
async def test_unknown_and_inactive_box_errors_match(url):
    execute("UPDATE boxes SET active = 0 WHERE box_id = 'claude_desktop'")
    note = {"summary": "hi", "parts": [{"text": "hi"}]}
    async with mcp_session(url, issue("troy")) as (session, _):
        before = counts()
        unknown = await session.call_tool("send", {**note, "to": "nobody"})
        inactive = await session.call_tool("send", {**note, "to": "claude_desktop"})
        assert counts() == before
    assert unknown.isError and inactive.isError
    assert text_of(unknown) == text_of(inactive)
    assert text_of(unknown).endswith("unknown box")
    assert "nobody" not in text_of(unknown)


@pytest.mark.anyio
async def test_secret_send_is_rejected_and_audited(url):
    token = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"
    header = "-----" + "BEGIN RSA PRIVATE KEY" + "-----"
    attempts = [
        ({"summary": f"here {token}", "parts": [{"text": "x"}]}, "github_token"),
        ({"summary": "key", "parts": [{"text": f"{header}\nMII"}]}, "private_key"),
    ]
    async with mcp_session(url, issue("troy")) as (session, _):
        for arguments, pattern in attempts:
            before = audit_rows()
            result = await session.call_tool(
                "send", {"to": "claude_desktop", **arguments}
            )
            assert result.isError
            text = text_of(result)
            assert f"secret detected ({pattern})" in text
            assert token not in text and header not in text
            added = audit_rows()[len(before) :]
            assert added == [("troy", "send_rejected", f"pattern={pattern}")]
    assert rows("SELECT count(*) FROM messages") == [(0,)]
    assert rows("SELECT count(*) FROM deliveries") == [(0,)]
    stored = repr(rows("SELECT * FROM audit_log")) + repr(
        rows("SELECT * FROM messages")
    )
    assert token not in stored
    assert "BEGIN RSA PRIVATE KEY" not in stored
    assert rows("SELECT message_id FROM audit_log WHERE action = 'send_rejected'") == [
        (None,),
        (None,),
    ]


@pytest.mark.anyio
async def test_check_box_over_mcp_is_audited_and_headers_only(url, repos):
    note = {"to": "claude_code", "summary": "fyi", "parts": [{"text": "body-text"}]}
    async with mcp_session(url, issue("troy")) as (session, _):
        for _ in range(3):
            await call(session, "send", note)

    async with mcp_session(url, issue("claude_code"), repos["repo-a"]) as (
        session,
        _,
    ):
        for arguments in ({}, {"repo": "*", "include_read": True}, {"limit": 2}):
            before = audit_rows()
            result = await call(session, "check_box", arguments)
            assert audit_rows()[len(before) :] == [("claude_code", "check", None)]
            for header in result["messages"]:
                assert "parts" not in header and "parts_json" not in header
                assert "body-text" not in repr(header)
        assert len((await call(session, "check_box", {"limit": 2}))["messages"]) == 2
        failed = await session.call_tool("check_box", {"repo": "unregistered"})
        assert failed.isError
        assert "unknown repo. Registered repos: repo-a, repo-b" in text_of(failed)
        assert "unregistered" not in text_of(failed)
