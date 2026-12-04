"""GET /events: header-only push against the in-process server, read with httpx."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
import httpx
import pytest

from postoffice import auth, context, db, events, mail, server
from tests.helpers import (
    audit_entries,
    call,
    deliveries,
    execute,
    issue,
    mcp_session,
    send,
    serve,
)

EVENT_KEYS = {
    "message_id",
    "thread_id",
    "sender_box",
    "kind",
    "repo_id",
    "summary",
    "response_expected",
}
MARKER = "zebra-marker-7d1f"


class Stream:
    """An open /events response, read one SSE block at a time."""

    def __init__(self, response: httpx.Response) -> None:
        self.response = response
        self.chunks = response.aiter_bytes()
        self.raw = b""
        self.buffer = b""

    async def block(self) -> bytes:
        """Return the next event or comment, without its blank line."""
        while b"\n\n" not in self.buffer:
            chunk = await anext(self.chunks)
            self.raw += chunk
            self.buffer += chunk
        block, _, self.buffer = self.buffer.partition(b"\n\n")
        return block

    async def event(self) -> dict[str, Any]:
        """Return the next event's data, skipping comments, within 2 seconds."""
        with anyio.fail_after(2):
            while True:
                block = await self.block()
                if block.startswith(b":"):
                    continue
                assert block.startswith(b"data: ") and b"\n" not in block
                data: dict[str, Any] = json.loads(block.removeprefix(b"data: "))
                return data


@asynccontextmanager
async def subscribe(
    url: str, token: str, headers: dict[str, str] | None = None
) -> AsyncIterator[Stream]:
    """Open /events and return once the server has subscribed the stream."""
    all_headers = {"Authorization": f"Bearer {token}", **(headers or {})}
    async with (
        httpx.AsyncClient(timeout=10) as client,
        client.stream("GET", f"{url}/events", headers=all_headers) as response,
    ):
        assert response.status_code == 200
        stream = Stream(response)
        with anyio.fail_after(2):
            assert await stream.block() == b": subscribed"
        yield stream


async def send_as(url: str, box: str, arguments: dict[str, Any]) -> str:
    """Send through an MCP session as `box`; return the message id."""
    async with mcp_session(url, issue(box)) as (session, _):
        sent = await call(session, "send", {"parts": [{"text": "hi"}], **arguments})
    message_id: str = sent["message_id"]
    return message_id


async def wait_notified(message_id: str) -> str:
    """Return claude_code's notified_at for a message once it is set."""
    with anyio.fail_after(2):
        while True:
            conn = db.connect()
            try:
                [row] = [
                    row
                    for row in deliveries(conn, message_id)
                    if row[0] == "claude_code"
                ]
            finally:
                conn.close()
            if row[4] is not None:
                notified_at: str = row[4]
                return notified_at
            await anyio.sleep(0.02)


@pytest.mark.anyio
async def test_repo_routing(url, repos):
    token = issue("claude_code")
    async with (
        subscribe(url, token, repos["repo-a"]) as repo_a,
        subscribe(url, token, repos["repo-b"]) as repo_b,
    ):
        task = await send_as(
            url,
            "claude_desktop",
            {"to": "claude_code@repo-a", "kind": "task", "summary": "fix it"},
        )
        received = await repo_a.event()
        note = await send_as(url, "troy", {"to": "claude_code", "summary": "fyi"})
        first_b = await repo_b.event()
    assert received == {
        "message_id": task,
        "thread_id": received["thread_id"],
        "sender_box": "claude_desktop",
        "kind": "task",
        "repo_id": "repo-a",
        "summary": "fix it",
        "response_expected": None,
    }
    assert first_b["message_id"] == note


@pytest.mark.anyio
async def test_untagged_note_reaches_every_repo(url, repos):
    token = issue("claude_code")
    async with (
        subscribe(url, token, repos["repo-a"]) as repo_a,
        subscribe(url, token, repos["repo-b"]) as repo_b,
    ):
        note = await send_as(url, "troy", {"to": "claude_code", "summary": "fyi"})
        assert (await repo_a.event())["message_id"] == note
        assert (await repo_b.event())["message_id"] == note


@pytest.mark.anyio
async def test_no_repo_gets_only_untagged(url, repos):
    async with subscribe(url, issue("claude_code")) as nowhere:
        await send_as(url, "troy", {"to": "claude_code@repo-a", "summary": "tagged"})
        note = await send_as(url, "troy", {"to": "claude_code", "summary": "untagged"})
        assert (await nowhere.event())["message_id"] == note


@pytest.mark.anyio
async def test_box_isolation(url, repos):
    async with subscribe(url, issue("claude_desktop"), repos["repo-a"]) as desktop:
        await send_as(url, "troy", {"to": "claude_code", "summary": "not yours"})
        await send_as(url, "troy", {"to": "claude_code@repo-a", "summary": "nor this"})
        mine = await send_as(url, "troy", {"to": "claude_desktop", "summary": "yours"})
        assert (await desktop.event())["message_id"] == mine


@pytest.mark.anyio
async def test_rejected_send_publishes_nothing(url, repos):
    async with subscribe(url, issue("claude_code"), repos["repo-a"]) as stream:
        async with mcp_session(url, issue("troy")) as (session, _):
            rejected = await session.call_tool(
                "send",
                {
                    "to": "claude_code",
                    "summary": "key",
                    "parts": [{"text": "AK" + "IA" + "QWERTYUPASDFGHJK"}],
                },
            )
            assert rejected.isError
        note = await send_as(url, "troy", {"to": "claude_code", "summary": "after"})
        assert (await stream.event())["message_id"] == note


@pytest.mark.anyio
async def test_events_carry_headers_only(url, repos):
    async with subscribe(url, issue("claude_code"), repos["repo-a"]) as stream:
        await send_as(
            url,
            "troy",
            {
                "to": "claude_code",
                "summary": "has a body",
                "parts": [{"text": f"body text {MARKER}"}, {"data": {"k": MARKER}}],
                "response_expected": True,
            },
        )
        event = await stream.event()
    assert set(event) == EVENT_KEYS
    assert event["response_expected"] is True
    assert b"parts" not in stream.raw
    assert MARKER.encode() not in stream.raw


@pytest.mark.anyio
async def test_replay_then_not_again(url, repos):
    conn = db.connect()
    try:
        early = send(
            conn, "troy", to="claude_code@repo-a", kind="task", summary="while away"
        )["message_id"]
        acked = send(conn, "troy", to="claude_code", summary="handled")["message_id"]
        with conn:
            mail.ack(conn, "claude_code", acked)
    finally:
        conn.close()
    token = issue("claude_code")
    async with subscribe(url, token, repos["repo-a"]) as stream:
        assert (await stream.event())["message_id"] == early
        await wait_notified(early)
    async with subscribe(url, token, repos["repo-a"]) as again:
        later = await send_as(url, "troy", {"to": "claude_code", "summary": "later"})
        assert (await again.event())["message_id"] == later
    conn = db.connect()
    try:
        [(_, _, _, acked_at, notified_at)] = deliveries(conn, acked)
    finally:
        conn.close()
    assert acked_at is not None and notified_at is None


@pytest.mark.anyio
async def test_replay_is_oldest_first(url, repos):
    conn = db.connect()
    try:
        sent = [
            send(conn, "troy", to="claude_code", summary=f"n{n}")["message_id"]
            for n in range(3)
        ]
    finally:
        conn.close()
    async with subscribe(url, issue("claude_code"), repos["repo-b"]) as stream:
        assert [(await stream.event())["message_id"] for _ in sent] == sent


@pytest.mark.anyio
async def test_notified_at_set_once(url, repos, clock):
    token = issue("claude_code")
    async with (
        subscribe(url, token, repos["repo-a"]) as first,
        subscribe(url, token, repos["repo-a"]) as second,
    ):
        task = await send_as(
            url, "troy", {"to": "claude_code@repo-a", "kind": "task", "summary": "go"}
        )
        assert (await first.event())["message_id"] == task
        notified_at = await wait_notified(task)
        assert (await second.event())["message_id"] == task
        # Each stream marks a delivery before it can write the next event.
        follow = await send_as(url, "troy", {"to": "claude_code", "summary": "next"})
        assert (await first.event())["message_id"] == follow
        assert (await second.event())["message_id"] == follow
    assert await wait_notified(task) == notified_at
    notify_rows = [row for row in audit_entries() if row[1] == "notify"]
    assert [row for row in notify_rows if row[2] == task] == [
        ("claude_code", "notify", task, None)
    ]


def cut_off(token: str, how: str) -> None:
    """Revoke `token`, or deactivate claude_code, the box it belongs to."""
    if how == "deactivate":
        execute("UPDATE boxes SET active = 0 WHERE box_id = 'claude_code'")
        return
    conn = db.connect()
    try:
        with conn:
            auth.revoke(conn, auth.hash_token(token)[:8])
    finally:
        conn.close()


async def rest_of(stream: Stream) -> bytes:
    """Read the stream to its end, within 2 seconds; return what was left."""
    rest = stream.buffer
    with anyio.fail_after(2):
        async for chunk in stream.chunks:
            rest += chunk
    return rest


@pytest.mark.anyio
async def test_revoked_stream_ends_before_the_next_event(url, repos):
    """A deactivated box can't be sent to, so only revoke reaches this path."""
    token = issue("claude_code")
    async with subscribe(url, token, repos["repo-a"]) as stream:
        cut_off(token, "revoke")
        late = await send_as(url, "troy", {"to": "claude_code", "summary": "late"})
        rest = await rest_of(stream)
    assert b"data:" not in rest
    conn = db.connect()
    try:
        [(_, _, _, _, notified_at)] = deliveries(conn, late)
    finally:
        conn.close()
    assert notified_at is None
    assert not [row for row in audit_entries() if row[1] == "notify"]


@pytest.mark.anyio
@pytest.mark.parametrize("how", ["revoke", "deactivate"])
async def test_cut_off_idle_stream_ends_at_the_heartbeat(url, monkeypatch, how):
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.1)
    token = issue("claude_code")
    async with subscribe(url, token) as stream:
        cut_off(token, how)
        rest = await rest_of(stream)
    assert b"data:" not in rest


@pytest.mark.anyio
@pytest.mark.parametrize(
    "authorization", [None, "Basic abc", "Bearer", "Bearer made-up-token", "revoked"]
)
async def test_unauthorized(url, authorization):
    if authorization == "revoked":
        token = issue("claude_code")
        conn = db.connect()
        try:
            with conn:
                auth.revoke(conn, auth.hash_token(token)[:8])
        finally:
            conn.close()
        authorization = f"Bearer {token}"
    headers = {} if authorization is None else {"Authorization": authorization}
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(f"{url}/events", headers=headers)
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


@pytest.mark.anyio
async def test_response_headers(url):
    headers = {"Authorization": f"Bearer {issue('claude_code')}"}
    async with (
        httpx.AsyncClient(timeout=10) as client,
        client.stream("GET", f"{url}/events", headers=headers) as response,
    ):
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"


@pytest.mark.anyio
async def test_heartbeat(url, monkeypatch):
    assert events.HEARTBEAT_SECONDS == 30
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.1)
    async with subscribe(url, issue("claude_code")) as stream:
        with anyio.fail_after(2):
            assert (await stream.block()).startswith(b":")


@pytest.mark.anyio
async def test_closed_stream_leaves_the_hub(postoffice_home):
    hub = events.Hub()
    identity = context.Identity("claude_code", "repo-a", "0" * 64)
    stream = events.stream(postoffice_home, hub, identity)
    assert await anext(stream) == b": subscribed\n\n"
    [subscriber] = hub.subscribers
    await stream.aclose()
    assert hub.subscribers == []
    with pytest.raises(anyio.ClosedResourceError):
        subscriber.receive.receive_nowait()


@pytest.mark.anyio
async def test_disconnect_leaves_the_hub(postoffice_home, monkeypatch):
    hubs: list[events.Hub] = []

    class RecordedHub(events.Hub):
        def __init__(self) -> None:
            super().__init__()
            hubs.append(self)

    monkeypatch.setattr(events, "Hub", RecordedHub)
    with serve(server.create_app(postoffice_home)) as base:
        [hub] = hubs
        async with subscribe(base, issue("claude_code")):
            assert len(hub.subscribers) == 1
        with anyio.fail_after(2):
            while hub.subscribers:
                await anyio.sleep(0.02)
