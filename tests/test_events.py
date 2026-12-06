"""GET /events: header-only push against the in-process server, read with httpx."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anyio
import httpx
import pytest
from starlette.requests import ClientDisconnect
from starlette.types import Message, Scope

from postoffice import admin, auth, context, db, events, mail, server
from tests import test_server
from tests.helpers import (
    audit_entries,
    call,
    deliveries,
    issue,
    mcp_session,
    send,
    serve,
    text_of,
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
async def test_admin_mail_is_audited_pushed_and_listed(url, repos):
    token = issue("claude_code")
    async with subscribe(url, token, repos["repo-a"]) as stream:
        admin_id = await send_as(
            url,
            "claude_desktop",
            {"to": "claude_code", "kind": "admin", "summary": "disk size?"},
        )
        pushed = await stream.event()
    assert pushed["message_id"] == admin_id
    assert (pushed["kind"], pushed["repo_id"]) == ("admin", None)
    assert pushed["sender_box"] == "claude_desktop"
    assert ("claude_desktop", "send", admin_id, None) in audit_entries()
    async with mcp_session(url, token, repos["repo-b"]) as (session, _):
        [header] = (await call(session, "check_box"))["messages"]
        letter = await call(session, "read", {"message_id": admin_id})
    assert (header["message_id"], header["kind"]) == (admin_id, "admin")
    assert header["recipient_repo"] is None
    assert (letter["kind"], letter["repo_id"]) == ("admin", None)


@pytest.mark.anyio
async def test_refused_admin_send_publishes_nothing(url, repos):
    async with subscribe(url, issue("claude_code"), repos["repo-a"]) as stream:
        async with mcp_session(url, issue("troy")) as (session, _):
            for target in (
                {"to": "claude_code", "repo": "repo-a"},
                {"to": "claude_code@repo-a"},
            ):
                rejected = await session.call_tool(
                    "send",
                    {
                        **target,
                        "kind": "admin",
                        "summary": "about the Mac",
                        "parts": [{"text": "hi"}],
                    },
                )
                assert rejected.isError
                assert text_of(rejected).endswith(
                    "admin mail is not about a repo; leave repo empty"
                )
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
async def test_inactive_repo_replays_only_untagged_until_reactivated(url, repos):
    conn = db.connect()
    try:
        tagged = send(conn, "troy", to="claude_code@repo-a", kind="task")["message_id"]
        note = send(conn, "troy", to="claude_code", summary="note")["message_id"]
        with conn:
            admin.deactivate_repo(conn, "repo-a")
    finally:
        conn.close()
    token = issue("claude_code")
    async with subscribe(url, token, repos["repo-a"]) as stream:
        assert (await stream.event())["message_id"] == note
        await wait_notified(note)
    conn = db.connect()
    try:
        with conn:
            admin.reactivate_repo(conn, "repo-a")
    finally:
        conn.close()
    async with subscribe(url, token, repos["repo-a"]) as again:
        assert (await again.event())["message_id"] == tagged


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
    conn = db.connect()
    try:
        with conn:
            if how == "deactivate":
                admin.deactivate_box(conn, "claude_code")
            else:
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
@pytest.mark.parametrize("box", ["grok", "troy"])
async def test_response_names_the_callers_box(url, box):
    if box == "grok":
        conn = db.connect()
        try:
            with conn:
                admin.add_box(conn, "grok", "GrokBot")
        finally:
            conn.close()
    headers = {"Authorization": f"Bearer {issue(box)}"}
    async with (
        httpx.AsyncClient(timeout=10) as client,
        client.stream("GET", f"{url}/events", headers=headers) as response,
    ):
        assert response.status_code == 200
        assert response.headers.get_list("x-postoffice-box") == [box]


@pytest.mark.parametrize("box", ["claude_code", "troy"])
def test_mcp_responses_name_the_callers_box(url, box):
    token = issue(box)
    response = test_server.post(url, test_server.INITIALIZE, token)
    assert response.status_code == 200
    assert response.headers.get_list("x-postoffice-box") == [box]
    session_id = response.headers["mcp-session-id"]
    listed = test_server.post(url, test_server.TOOLS_LIST, token, session_id)
    assert listed.status_code == 200
    assert listed.headers.get_list("x-postoffice-box") == [box]


def test_refusals_and_healthz_name_no_box(url):
    unknown = test_server.post(url, test_server.INITIALIZE, "made-up-token")
    assert unknown.status_code == 401
    assert "x-postoffice-box" not in unknown.headers
    opened = test_server.post(url, test_server.INITIALIZE, issue("claude_code"))
    session_id = opened.headers["mcp-session-id"]
    other = issue("claude_desktop")
    forbidden = test_server.post(url, test_server.TOOLS_LIST, other, session_id)
    assert forbidden.status_code == 403
    assert "x-postoffice-box" not in forbidden.headers
    health = httpx.get(f"{url}/healthz", timeout=10)
    assert health.status_code == 200
    assert "x-postoffice-box" not in health.headers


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
    identity = context.Identity("claude_code", "repo-a", "0" * 64, "internal")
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


def test_limit_defaults():
    assert events.QUEUE_MAX_EVENTS == 100
    assert events.MAX_STREAMS_PER_BOX == 16


def delivery_event(n: int) -> mail.DeliveryEvent:
    """Return a made-up untagged delivery to claude_code."""
    event: mail.Event = {
        "message_id": f"m{n}",
        "thread_id": f"t{n}",
        "sender_box": "troy",
        "kind": "note",
        "repo_id": None,
        "summary": f"n{n}",
        "response_expected": None,
    }
    return {"recipient_box": "claude_code", "recipient_repo": None, "event": event}


@pytest.mark.anyio
async def test_overflow_drops_only_the_full_subscriber(monkeypatch):
    monkeypatch.setattr(events, "QUEUE_MAX_EVENTS", 2)
    hub = events.Hub()
    drained = hub.subscribe("claude_code", None)
    unread = hub.subscribe("claude_code", None)
    received = []
    for n in range(3):
        hub.publish([delivery_event(n)])
        received.append(drained.receive.receive_nowait()["message_id"])
    assert received == ["m0", "m1", "m2"]
    assert hub.subscribers == [drained]
    assert unread.dropped and not drained.dropped
    with pytest.raises(anyio.ClosedResourceError):
        unread.receive.receive_nowait()
    hub.unsubscribe(unread)
    assert hub.subscribers == [drained]


@pytest.mark.anyio
async def test_overflowed_stream_ends_and_replay_catches_up(
    postoffice_home, monkeypatch, clock
):
    monkeypatch.setattr(events, "QUEUE_MAX_EVENTS", 2)
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.1)
    token = issue("claude_code")
    identity = context.Identity("claude_code", None, auth.hash_token(token), "internal")
    hub = events.Hub()
    stream = events.stream(postoffice_home, hub, identity)
    assert await anext(stream) == b": subscribed\n\n"
    conn = db.connect()
    try:
        sent = []
        for n in range(3):
            message_id = send(conn, "troy", to="claude_code", summary=f"n{n}")[
                "message_id"
            ]
            sent.append(message_id)
            hub.publish(mail.message_events(conn, message_id))
    finally:
        conn.close()
    with pytest.raises(StopAsyncIteration):
        await anext(stream)
    assert hub.subscribers == []
    conn = db.connect()
    try:
        assert [deliveries(conn, message_id)[0][4] for message_id in sent] == [None] * 3
    finally:
        conn.close()
    assert not [row for row in audit_entries() if row[1] == "notify"]

    again = events.stream(postoffice_home, hub, identity)
    assert await anext(again) == b": subscribed\n\n"
    replayed = [json.loads((await anext(again)).removeprefix(b"data: ")) for _ in sent]
    assert [event["message_id"] for event in replayed] == sent
    # The heartbeat comes after the last event is marked.
    assert await anext(again) == events.HEARTBEAT
    await again.aclose()
    conn = db.connect()
    try:
        assert all(deliveries(conn, message_id)[0][4] for message_id in sent)
    finally:
        conn.close()
    notify_rows = [row for row in audit_entries() if row[1] == "notify"]
    assert notify_rows == [("claude_code", "notify", m, None) for m in sent]


@pytest.mark.anyio
async def test_stream_cap_per_box(postoffice_home, monkeypatch, repos):
    monkeypatch.setattr(events, "MAX_STREAMS_PER_BOX", 2)
    hubs: list[events.Hub] = []

    class RecordedHub(events.Hub):
        def __init__(self) -> None:
            super().__init__()
            hubs.append(self)

    monkeypatch.setattr(events, "Hub", RecordedHub)
    token = issue("claude_code")
    with serve(server.create_app(postoffice_home)) as base:
        [hub] = hubs
        async with subscribe(base, token, repos["repo-a"]) as first:
            async with subscribe(base, token, repos["repo-a"]) as second:
                conn = db.connect()
                try:
                    waiting = send(conn, "troy", to="claude_code@repo-b")["message_id"]
                finally:
                    conn.close()
                audit_before = audit_entries()
                headers = {"Authorization": f"Bearer {token}", **repos["repo-b"]}
                async with httpx.AsyncClient(timeout=10) as client:
                    refused = await client.get(f"{base}/events", headers=headers)
                assert refused.status_code == 429
                assert refused.json() == {"error": "too many streams"}
                assert hub.streams("claude_code") == 2
                assert audit_entries() == audit_before
                conn = db.connect()
                try:
                    [(_, _, _, _, notified_at)] = deliveries(conn, waiting)
                finally:
                    conn.close()
                assert notified_at is None

                note = await send_as(
                    base, "troy", {"to": "claude_code", "summary": "both"}
                )
                assert (await first.event())["message_id"] == note
                assert (await second.event())["message_id"] == note
                async with subscribe(base, issue("claude_desktop")):
                    pass
            with anyio.fail_after(2):
                while hub.streams("claude_code") > 1:
                    await anyio.sleep(0.02)
            async with subscribe(base, token, repos["repo-a"]):
                assert hub.streams("claude_code") == 2


@pytest.mark.anyio
async def test_overflow_drop_frees_the_slot(postoffice_home, monkeypatch):
    monkeypatch.setattr(events, "MAX_STREAMS_PER_BOX", 1)
    monkeypatch.setattr(events, "QUEUE_MAX_EVENTS", 1)
    hub = events.Hub()
    identity = context.Identity("claude_code", None, "0" * 64, "internal")
    first = events.response(postoffice_home, hub, identity)
    assert first.status_code == 200
    assert events.response(postoffice_home, hub, identity).status_code == 429
    hub.publish([delivery_event(0), delivery_event(1)])
    assert hub.subscribers == []
    assert events.response(postoffice_home, hub, identity).status_code == 200
    assert hub.streams("claude_code") == 1


@pytest.mark.anyio
async def test_unstarted_response_frees_the_slot(postoffice_home):
    hub = events.Hub()
    identity = context.Identity("claude_code", None, "0" * 64, "internal")
    response = events.response(postoffice_home, hub, identity)
    assert hub.streams("claude_code") == 1

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    async def gone(message: Message) -> None:
        raise OSError("client gone")

    scope: Scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
    with pytest.raises(ClientDisconnect):
        await response(scope, receive, gone)
    assert hub.subscribers == []
