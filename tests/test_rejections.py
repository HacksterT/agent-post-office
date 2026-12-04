import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession

from postoffice import audit, db, server
from tests.helpers import (
    FakeClock,
    audit_entries,
    call,
    issue,
    mcp_session,
    serve,
    text_of,
)

GITHUB_TOKEN = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"
PRIVATE_KEY = "-----" + "BEGIN RSA PRIVATE KEY" + "-----"
SECRET_SUMMARY = "deploy key inside"
SECRETS = {"github_token": f"token {GITHUB_TOKEN}", "private_key": f"{PRIVATE_KEY}\nM"}
NOTE = "handled, see"
REJECTION_DETAIL = re.compile(r"pattern=[a-z_]+( suppressed=[0-9]+)?")


class Rejecting:
    """A served create_app(home, clock=FakeClock()), with its URL and clock."""

    def __init__(self, url: str, clock: FakeClock) -> None:
        self.url = url
        self.clock = clock


@pytest.fixture
def rejecting(postoffice_home: Path) -> Iterator[Rejecting]:
    clock = FakeClock()
    with serve(server.create_app(postoffice_home, clock=clock)) as url:
        yield Rejecting(url, clock)


async def reject_send(
    session: ClientSession, pattern: str = "github_token", times: int = 1
) -> None:
    """Send secret-bearing mail `times` times; each call must fail the same way."""
    for _ in range(times):
        result = await session.call_tool(
            "send",
            {
                "to": "claude_desktop",
                "summary": SECRET_SUMMARY,
                "parts": [{"text": SECRETS[pattern]}],
            },
        )
        assert result.isError
        assert f"secret detected ({pattern})" in text_of(result)


async def reject_ack(session: ClientSession, message_id: str, times: int = 1) -> None:
    """Ack with a secret-bearing note `times` times; each call must fail the same way."""
    for _ in range(times):
        result = await session.call_tool(
            "ack", {"message_id": message_id, "note": f"{NOTE} {GITHUB_TOKEN}"}
        )
        assert result.isError
        assert "secret detected (github_token)" in text_of(result)


def rejections() -> list[tuple[str, str, str]]:
    """Return (box, action, detail) of every rejection row, checking what each holds."""
    found = []
    for box_id, action, message_id, detail in audit_entries():
        assert_clean(detail)
        if action.endswith("_rejected"):
            assert message_id is None
            assert REJECTION_DETAIL.fullmatch(detail)
            found.append((box_id, action, detail))
    return found


def assert_clean(value: Any) -> None:
    text = repr(value)
    for leaked in (GITHUB_TOKEN, "BEGIN RSA PRIVATE KEY", SECRET_SUMMARY, NOTE):
        assert leaked not in text


@pytest.mark.anyio
async def test_repeated_rejections_in_the_window_write_one_row(rejecting):
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        for _ in range(25):
            await reject_send(session)
            rejecting.clock.now += 1
    assert rejections() == [("troy", "send_rejected", "pattern=github_token")]
    conn = db.connect()
    try:
        assert_clean(conn.execute("SELECT * FROM audit_log").fetchall())
        assert conn.execute("SELECT count(*) FROM messages").fetchone() == (0,)
    finally:
        conn.close()


@pytest.mark.anyio
async def test_suppressed_count_is_written_after_the_window(rejecting):
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        await reject_send(session, times=8)
        rejecting.clock.now += server.REJECTION_WINDOW_SECONDS
        await reject_send(session)
        assert rejections() == [
            ("troy", "send_rejected", "pattern=github_token"),
            ("troy", "send_rejected", "pattern=github_token suppressed=7"),
        ]
        rejecting.clock.now += server.REJECTION_WINDOW_SECONDS - 1
        await reject_send(session)
    assert len(rejections()) == 2


@pytest.mark.anyio
async def test_rejection_after_the_window_with_none_suppressed(rejecting):
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        await reject_send(session)
        rejecting.clock.now += server.REJECTION_WINDOW_SECONDS + 1
        await reject_send(session)
    assert rejections() == [("troy", "send_rejected", "pattern=github_token")] * 2


@pytest.mark.anyio
async def test_each_pattern_and_box_gets_its_own_first_row(rejecting):
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        for pattern in ("github_token", "private_key", "github_token", "private_key"):
            await reject_send(session, pattern)
    async with mcp_session(rejecting.url, issue("claude_code")) as (session, _):
        await reject_send(session, times=3)
    assert rejections() == [
        ("troy", "send_rejected", "pattern=github_token"),
        ("troy", "send_rejected", "pattern=private_key"),
        ("claude_code", "send_rejected", "pattern=github_token"),
    ]


@pytest.mark.anyio
async def test_ack_rejections_are_coalesced_apart_from_send(rejecting):
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "hi", "parts": [{"text": "x"}]},
        )
    async with mcp_session(rejecting.url, issue("claude_desktop")) as (session, _):
        await reject_ack(session, sent["message_id"], times=20)
        await reject_send(session, times=3)
    assert rejections() == [
        ("claude_desktop", "ack_rejected", "pattern=github_token"),
        ("claude_desktop", "send_rejected", "pattern=github_token"),
    ]
    conn = db.connect()
    try:
        assert_clean(conn.execute("SELECT * FROM audit_log").fetchall())
    finally:
        conn.close()


@pytest.mark.anyio
async def test_put_file_rejections_are_coalesced(rejecting):
    arguments = {
        "filename": "notes.md",
        "media_type": "text/markdown",
        "content": SECRETS["github_token"],
    }
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        for _ in range(5):
            result = await session.call_tool("put_file", arguments)
            assert result.isError
            assert "secret detected (github_token)" in text_of(result)
    assert rejections() == [("troy", "put_file_rejected", "pattern=github_token")]


@pytest.mark.anyio
async def test_failed_first_row_leaves_the_next_rejection_written(
    rejecting, monkeypatch
):
    record = audit.record
    calls = 0

    def fail_once(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("disk full")
        record(*args, **kwargs)

    monkeypatch.setattr(audit, "record", fail_once)
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        result = await session.call_tool(
            "send",
            {"to": "claude_desktop", "summary": "x", "parts": [{"text": GITHUB_TOKEN}]},
        )
        assert result.isError
        assert rejections() == []
        rejecting.clock.now += 1
        await reject_send(session)
        await reject_send(session)
    assert rejections() == [("troy", "send_rejected", "pattern=github_token")]


@pytest.mark.anyio
async def test_each_app_keeps_its_own_counts(rejecting, postoffice_home):
    async with mcp_session(rejecting.url, issue("troy")) as (session, _):
        await reject_send(session, times=2)
    with serve(server.create_app(postoffice_home, clock=rejecting.clock)) as url:
        async with mcp_session(url, issue("troy")) as (session, _):
            await reject_send(session, times=2)
    assert rejections() == [("troy", "send_rejected", "pattern=github_token")] * 2
