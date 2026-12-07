"""Doors: an internal and a tunnel listener over one store, and layer 1 for tunnel mail.

Each test runs two create_app instances, one per door, on random ports over
the one temporary home. `duet` is a tunnel box whose allowed list is
`[claude_code]`; the seeded boxes stay internal.
"""

import base64
import json
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import AsyncExitStack, ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.server.lowlevel.server import request_ctx
from mcp.types import CallToolResult

from postoffice import auth, cli, counter, db, events, ids, mail, pin, server
from tests import test_postmaster
from tests.helpers import (
    FakeClock,
    audit_entries,
    call,
    issue,
    mcp_session,
    serve,
    text_of,
)

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
UNAUTHORIZED = {"error": "unauthorized"}

# The stub model and the rules file, as fixtures here too.
model = test_postmaster.model
rules = test_postmaster.rules
MiB = 1048576


@dataclass
class Doors:
    internal: str
    tunnel: str
    clock: FakeClock


def admin(*argv: str) -> None:
    assert cli.main(["admin", *argv]) == 0


@pytest.fixture
def doors(postoffice_home: Path) -> Iterator[Doors]:
    """Both listeners over one home, with duet on the tunnel door."""
    admin("add-box", "duet", "--name", "Duet")
    admin("set-door", "duet", "tunnel")
    admin("allow-recipient", "duet", "claude_code")
    clock = FakeClock()
    with (
        serve(server.create_app(postoffice_home, clock=clock)) as internal,
        serve(server.create_app(postoffice_home, clock=clock, door="tunnel")) as tunnel,
    ):
        yield Doors(internal, tunnel, clock)


def open_counter() -> str:
    """Set a PIN and open the counter with it; return the closing time."""
    conn = db.connect()
    try:
        with conn:
            pin.set_pin(conn, "4826")
        return counter.open_counter(conn, "4826")
    finally:
        conn.close()


def prefix(token: str) -> str:
    return auth.hash_token(token)[: auth.MIN_PREFIX_LEN]


async def initialize(url: str, token: str) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}", **MCP_HEADERS}
    async with httpx.AsyncClient(timeout=10) as client:
        return await client.post(f"{url}/mcp", headers=headers, json=INITIALIZE)


async def get_events(url: str, token: str) -> int:
    """Return the status of GET /events, closing a stream that opened."""
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx.AsyncClient(timeout=10) as client,
        client.stream("GET", f"{url}/events", headers=headers) as response,
    ):
        if response.status_code != 200:
            await response.aread()
            assert response.json() == UNAUTHORIZED
        return response.status_code


def auth_fails() -> list[str]:
    return [row[3] for row in audit_entries() if row[1] == "auth_fail"]


def rows(action: str) -> list[tuple[Any, ...]]:
    return [row for row in audit_entries() if row[1] == action]


def message_count() -> int:
    conn = db.connect()
    try:
        count: int = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        return count
    finally:
        conn.close()


def delivered_to(message_id: str) -> list[str]:
    conn = db.connect()
    try:
        return [
            row[0]
            for row in conn.execute(
                "SELECT recipient_box FROM deliveries WHERE message_id = ?"
                " ORDER BY recipient_box",
                (message_id,),
            )
        ]
    finally:
        conn.close()


# --- door binding -------------------------------------------------------------


@pytest.mark.anyio
async def test_a_token_works_only_on_its_door(doors):
    duet = issue("duet")
    code = issue("claude_code")
    for url, token in ((doors.internal, duet), (doors.tunnel, code)):
        response = await initialize(url, token)
        assert (response.status_code, response.json()) == (401, UNAUTHORIZED)
        assert await get_events(url, token) == 401
    for url, token, box in (
        (doors.tunnel, duet, "duet"),
        (doors.internal, code, "claude_code"),
    ):
        assert (await initialize(url, token)).status_code == 200
        assert await get_events(url, token) == 200
        async with mcp_session(url, token) as (session, _):
            assert (await call(session, "whoami"))["box_id"] == box


@pytest.mark.anyio
async def test_wrong_door_is_answered_like_an_unknown_token(doors):
    wrong = await initialize(doors.internal, issue("duet"))
    unknown = await initialize(doors.internal, "po_" + "z" * 43)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.content == unknown.content
    assert wrong.headers.get("content-type") == unknown.headers.get("content-type")


@pytest.mark.anyio
async def test_wrong_door_writes_one_auth_fail_row_naming_the_box_door(doors):
    duet = issue("duet")
    code = issue("claude_code")
    for _ in range(3):
        await initialize(doors.internal, duet)
        await get_events(doors.internal, duet)
        await initialize(doors.tunnel, code)
    assert auth_fails() == [
        f"hash={prefix(duet)} door=tunnel",
        f"hash={prefix(code)} door=internal",
    ]
    for detail in auth_fails():
        assert duet not in detail and code not in detail
    assert rows("whoami") == []


@pytest.mark.anyio
async def test_wrong_door_auth_fail_follows_the_limits(postoffice_home):
    admin("add-box", "duet", "--name", "Duet")
    admin("set-door", "duet", "tunnel")
    duet = issue("duet")

    async def ok(scope, receive, send):
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    clock = FakeClock()
    app = server.AuthMiddleware(ok, postoffice_home, "internal", clock=clock)
    transport = httpx.ASGITransport(app=app)
    headers = {"Authorization": f"Bearer {duet}"}
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        for _ in range(4):
            assert (await client.post("/mcp", headers=headers)).status_code == 401
        clock.now += server.AUTH_FAIL_WINDOW_SECONDS
        assert (await client.post("/mcp", headers=headers)).status_code == 401
    p = prefix(duet)
    assert auth_fails() == [
        f"hash={p} door=tunnel",
        f"hash={p} door=tunnel suppressed=3",
    ]


@pytest.mark.anyio
async def test_set_door_moves_a_box_to_the_other_listener(doors):
    code = issue("claude_code")
    assert (await initialize(doors.internal, code)).status_code == 200
    assert (await initialize(doors.tunnel, code)).status_code == 401
    admin("set-door", "claude_code", "tunnel")
    response = await initialize(doors.internal, code)
    assert (response.status_code, response.json()) == (401, UNAUTHORIZED)
    assert await get_events(doors.internal, code) == 401
    assert (await initialize(doors.tunnel, code)).status_code == 200
    assert auth_fails()[-1] == f"hash={prefix(code)} door=tunnel"


@pytest.mark.anyio
async def test_set_door_ends_an_open_session_on_the_old_listener(doors):
    code = issue("claude_code")
    opened = await initialize(doors.internal, code)
    assert opened.status_code == 200
    headers = {
        "Authorization": f"Bearer {code}",
        "mcp-session-id": opened.headers["mcp-session-id"],
        "mcp-protocol-version": "2025-11-25",
        **MCP_HEADERS,
    }
    initialized = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    whoami = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "whoami", "arguments": {}},
    }
    async with httpx.AsyncClient(timeout=10) as client:
        url = f"{doors.internal}/mcp"
        assert (await client.post(url, headers=headers, json=initialized)).is_success
        assert (await client.post(url, headers=headers, json=whoami)).is_success
        admin("set-door", "claude_code", "tunnel")
        response = await client.post(url, headers=headers, json=whoami)
    assert (response.status_code, response.json()) == (401, UNAUTHORIZED)
    assert rows("whoami") == [("claude_code", "whoami", None, None)]


async def open_stream(url: str, token: str, client: httpx.AsyncClient) -> Any:
    headers = {"Authorization": f"Bearer {token}"}
    request = client.build_request("GET", f"{url}/events", headers=headers)
    response = await client.send(request, stream=True)
    assert response.status_code == 200
    return response


async def read_to_end(response: httpx.Response) -> bytes:
    rest = b""
    with anyio.fail_after(3):
        async for chunk in response.aiter_bytes():
            rest += chunk
    return rest


@pytest.mark.anyio
async def test_set_door_ends_an_open_stream_before_the_next_event(doors):
    code = issue("claude_code")
    async with httpx.AsyncClient(timeout=10) as client:
        response = await open_stream(doors.internal, code, client)
        try:
            admin("set-door", "claude_code", "tunnel")
            async with mcp_session(doors.internal, issue("troy")) as (session, _):
                await call(
                    session,
                    "send",
                    {"to": "claude_code", "summary": "late", "parts": [{"text": "x"}]},
                )
            rest = await read_to_end(response)
        finally:
            await response.aclose()
    assert rest.startswith(b": subscribed")
    assert b"data:" not in rest
    assert rows("notify") == []


@pytest.mark.anyio
async def test_set_door_ends_an_idle_stream_at_the_heartbeat(doors, monkeypatch):
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.1)
    duet = issue("duet")
    async with httpx.AsyncClient(timeout=10) as client:
        response = await open_stream(doors.tunnel, duet, client)
        try:
            admin("set-door", "duet", "internal")
            rest = await read_to_end(response)
        finally:
            await response.aclose()
    assert b"data:" not in rest


def test_create_app_refuses_an_unknown_door(postoffice_home):
    with pytest.raises(ValueError, match="door must be one of internal, tunnel"):
        server.create_app(postoffice_home, door="sideways")


# --- tunnel send rules --------------------------------------------------------


async def put(
    session: ClientSession, media_type: str, content: str, name: str = "f.txt"
) -> str:
    stored = await call(
        session,
        "put_file",
        {"filename": name, "media_type": media_type, "content": content},
    )
    blob_id: str = stored["blob_id"]
    return blob_id


def blob(blob_id: str, **extra: str) -> dict[str, str]:
    return {"url": f"blob:sha256:{blob_id}", **extra}


async def refused(session: ClientSession, rule: str, **arguments: Any) -> None:
    arguments.setdefault("to", "claude_code")
    arguments.setdefault("summary", "tunnel letter")
    result = await session.call_tool("send", arguments)
    assert result.isError
    assert text_of(result) == f"Error executing tool send: {mail.TUNNEL_REFUSALS[rule]}"


async def sent(session: ClientSession, **arguments: Any) -> str:
    arguments.setdefault("to", "claude_code")
    arguments.setdefault("summary", "tunnel letter")
    result = await call(session, "send", arguments)
    message_id: str = result["message_id"]
    return message_id


def test_tunnel_refusal_texts():
    assert mail.TUNNEL_REFUSALS == {
        "recipient": "tunnel mail may go only to this box's allowed recipients",
        "kind": "tunnel mail must be a note or a task",
        "text_size": "tunnel mail carries at most 32768 bytes of text",
        "file_type": "tunnel mail files must be text/* or application/json",
        "file_size": "tunnel mail files must be at most 1048576 bytes (1 MiB)",
        "hour_limit": "tunnel boxes may store at most 20 files an hour and 100 a day",
        "day_limit": "tunnel boxes may store at most 20 files an hour and 100 a day",
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    "case",
    [
        "recipient",
        "recipient_list",
        "kind",
        "text_size",
        "data_size",
        "file_size",
        "file_type_part",
        "file_type_blob",
        "file_type_parameters",
    ],
)
async def test_tunnel_refusals_store_nothing(doors, case):
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        small = await put(session, "text/plain", "small file")
        arguments: dict[str, Any] = {"parts": [{"text": "hello"}]}
        if case == "recipient":
            rule = "recipient"
            arguments["to"] = "claude_desktop"
        elif case == "recipient_list":
            rule = "recipient"
            arguments["to"] = ["claude_code", "troy"]
        elif case == "kind":
            rule = "kind"
            arguments["kind"] = "admin"
        elif case == "text_size":
            rule = "text_size"
            arguments["parts"] = [{"text": "a" * 33792}]
        elif case == "data_size":
            rule = "text_size"
            arguments["parts"] = [{"text": "a" * 32000}, {"data": {"k": "b" * 800}}]
        elif case == "file_size":
            rule = "file_size"
            big = await put(session, "text/plain", "a" * (2 * MiB))
            arguments["parts"] = [{"text": "see file"}, blob(big)]
        elif case == "file_type_part":
            rule = "file_type"
            arguments["parts"] = [blob(small, mediaType="application/zip")]
        elif case == "file_type_blob":
            rule = "file_type"
            yaml = await put(session, "application/yaml", "a: 1\n", "f.yaml")
            arguments["parts"] = [blob(yaml)]
        else:
            rule = "file_type"
            arguments["parts"] = [blob(small, mediaType="text/plain; charset=utf-8")]
        before = audit_entries()
        await refused(session, rule, **arguments)
        await refused(session, rule, **arguments)
    assert message_count() == 0
    assert rows("send") == []
    new = audit_entries()[len(before) :]
    assert new == [("duet", "send_rejected", None, f"rule={rule}")]


@pytest.mark.anyio
async def test_tunnel_refusal_rows_coalesce_per_rule(doors):
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        for _ in range(3):
            await refused(session, "recipient", to="troy", parts=[{"text": "x"}])
            await refused(session, "kind", kind="admin", parts=[{"text": "x"}])
        doors.clock.now += server.REJECTION_WINDOW_SECONDS
        await refused(session, "recipient", to="troy", parts=[{"text": "x"}])
    assert rows("send_rejected") == [
        ("duet", "send_rejected", None, "rule=recipient"),
        ("duet", "send_rejected", None, "rule=kind"),
        ("duet", "send_rejected", None, "rule=recipient suppressed=2"),
    ]


@pytest.mark.anyio
async def test_a_tunnel_box_with_an_empty_list_may_write_to_no_one(doors):
    admin("set-door", "claude_desktop", "tunnel")
    async with mcp_session(doors.tunnel, issue("claude_desktop")) as (session, _):
        for to in ("claude_code", "troy", "duet", "claude_desktop"):
            await refused(session, "recipient", to=to, parts=[{"text": "x"}])
    assert message_count() == 0
    assert rows("send_rejected") == [
        ("claude_desktop", "send_rejected", None, "rule=recipient")
    ]


@pytest.mark.anyio
async def test_tunnel_box_keeps_the_earlier_checks(doors):
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        result = await session.call_tool(
            "send", {"to": "ghost", "summary": "s", "parts": [{"text": "x"}]}
        )
        assert text_of(result) == "Error executing tool send: unknown box"
        result = await session.call_tool(
            "send",
            {"to": "claude_code", "summary": "s", "parts": [{"text": "a" * 70000}]},
        )
        assert "message too large" in text_of(result)
    assert rows("send_rejected") == []


@pytest.mark.anyio
async def test_tunnel_boundaries_are_delivered(doors):
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        markdown = await put(session, "text/markdown", "m" * MiB, "notes.md")
        payload = base64.b64encode(json.dumps({"k": "v"}).encode()).decode()
        stored = await call(
            session,
            "put_file",
            {
                "filename": "d.json",
                "media_type": "application/json",
                "content": payload,
                "encoding": "base64",
            },
        )
        letters = [
            await sent(session, parts=[{"text": "a" * 32768}]),
            await sent(session, parts=[{"text": "é" * 16384}]),
            await sent(session, parts=[{"text": "a" * 32000}, {"data": "b" * 766}]),
            await sent(session, parts=[blob(markdown)]),
            await sent(session, parts=[blob(stored["blob_id"])]),
            await sent(session, parts=[blob(markdown, mediaType="TEXT/Markdown")]),
        ]
        await refused(session, "text_size", parts=[{"text": "é" * 16385}])
    for message_id in letters:
        assert delivered_to(message_id) == ["claude_code"]
    assert len(rows("send")) == len(letters)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "rule", ["recipient", "kind", "text_size", "file_type", "file_size"]
)
async def test_layer_1_still_refuses_while_the_counter_is_open(doors, rule):
    open_counter()
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        arguments: dict[str, Any] = {"parts": [{"text": "hello"}]}
        if rule == "recipient":
            arguments["to"] = "claude_desktop"
        elif rule == "kind":
            arguments["kind"] = "admin"
        elif rule == "text_size":
            arguments["parts"] = [{"text": "a" * 32769}]
        elif rule == "file_type":
            yaml = await put(session, "application/yaml", "a: 1\n", "f.yaml")
            arguments["parts"] = [blob(yaml)]
        else:
            big = await put(session, "text/plain", "a" * (MiB + 1))
            arguments["parts"] = [blob(big)]
        await refused(session, rule, **arguments)
    assert message_count() == 0
    assert rows("send") == []
    assert rows("send_rejected") == [("duet", "send_rejected", None, f"rule={rule}")]


# --- volume -------------------------------------------------------------------


def seed(box_id: str, count: int, age: timedelta) -> None:
    """Store `count` letters from `box_id`, each `age` old."""
    created_at = (datetime.now(UTC) - age).isoformat(timespec="milliseconds")
    created_at = created_at.replace("+00:00", "Z")
    conn = db.connect()
    try:
        with conn:
            for _ in range(count):
                message_id = ids.new_ulid()
                conn.execute(
                    "INSERT INTO messages (message_id, thread_id, sender_box,"
                    " origin, kind, summary, parts_json, created_at)"
                    " VALUES (?, ?, ?, 'agent', 'note', 'seeded', '[]', ?)",
                    (message_id, message_id, box_id, created_at),
                )
    finally:
        conn.close()


def over_limit_rows() -> list[tuple[Any, ...]]:
    return rows("tunnel_over_limit")


async def send_letters(url: str, box: str, count: int, to: str) -> list[str]:
    async with mcp_session(url, issue(box)) as (session, _):
        return [await sent(session, to=to, parts=[{"text": "x"}]) for _ in range(count)]


def screening(message_id: str) -> tuple[str, str, str | None] | None:
    conn = db.connect()
    try:
        row: tuple[str, str, str | None] | None = conn.execute(
            "SELECT status, rules, reason FROM screenings WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        return row
    finally:
        conn.close()


OVER_LIMIT = ("certified", "[]", "over the tunnel volume limit")


@pytest.mark.anyio
async def test_the_21st_letter_in_an_hour_is_marked_and_certified(doors, model, rules):
    seed("duet", 19, timedelta(minutes=30))
    seed("duet", 5, timedelta(hours=3))
    twentieth, twenty_first = await send_letters(doors.tunnel, "duet", 2, "claude_code")
    assert over_limit_rows() == [
        ("duet", "tunnel_over_limit", twenty_first, "hour=21 day=26")
    ]
    assert rows("postmaster_certified") == [
        (None, "postmaster_certified", twenty_first, "cause=over_limit rules=")
    ]
    assert rows("postmaster_alert") == [
        (None, "postmaster_alert", twenty_first, "event=certified rules=")
    ]
    # Only the 20th reached the model; the 21st was held without a request.
    assert len(model.requests) == 1
    cleared = screening(twentieth)
    assert cleared is not None and cleared[0] == "clear"
    assert screening(twenty_first) == OVER_LIMIT
    # Still stored with its deliveries, but hidden from the recipient.
    assert delivered_to(twentieth) == delivered_to(twenty_first) == ["claude_code"]
    sends = [row[2] for row in rows("send")]
    assert sends == [twentieth, twenty_first]
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*"})
    found = [header["message_id"] for header in listed["messages"]]
    assert twentieth in found
    assert twenty_first not in found


@pytest.mark.anyio
async def test_the_101st_letter_in_a_day_is_marked_and_certified(doors):
    seed("duet", 99, timedelta(hours=2))
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        results = [
            await call(
                session,
                "send",
                {"to": "claude_code", "summary": "s", "parts": [{"text": "x"}]},
            )
            for _ in range(2)
        ]
    hundredth, hundred_first = (result["message_id"] for result in results)
    assert all(result["certified"] is True for result in results)
    assert over_limit_rows() == [
        ("duet", "tunnel_over_limit", hundred_first, "hour=2 day=101")
    ]
    # The postmaster is off: the 100th is held as unscreened, the 101st as
    # over the limit.
    assert screening(hundredth) == ("certified", "[]", "postmaster off")
    assert screening(hundred_first) == OVER_LIMIT
    assert [row[3] for row in rows("postmaster_certified")] == [
        "cause=unscreened rules=",
        "cause=over_limit rules=",
    ]
    assert delivered_to(hundredth) == delivered_to(hundred_first) == ["claude_code"]


@pytest.mark.anyio
async def test_letters_older_than_a_day_are_not_counted(doors):
    seed("duet", 200, timedelta(hours=25))
    await send_letters(doors.tunnel, "duet", 3, "claude_code")
    assert over_limit_rows() == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("seeded", "age", "counts"),
    [
        (20, timedelta(minutes=30), "hour=21 day=21"),
        (100, timedelta(hours=2), "hour=1 day=101"),
    ],
)
async def test_over_limit_is_certified_while_the_counter_is_open(
    doors, seeded, age, counts
):
    open_counter()
    seed("duet", seeded, age)
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        result = await call(
            session,
            "send",
            {"to": "claude_code", "summary": "s", "parts": [{"text": "x"}]},
        )
    message_id = result["message_id"]
    assert result["certified"] is True
    assert screening(message_id) == OVER_LIMIT
    assert over_limit_rows() == [("duet", "tunnel_over_limit", message_id, counts)]
    assert rows("postmaster_certified") == [
        (None, "postmaster_certified", message_id, "cause=over_limit rules=")
    ]
    assert rows("postmaster_alert") == [
        (None, "postmaster_alert", message_id, "event=certified rules=")
    ]
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*"})
    assert listed["messages"] == []


def test_over_limit_counts_only_tunnel_boxes(doors):
    seed("claude_desktop", 30, timedelta(minutes=1))
    seed("duet", 30, timedelta(minutes=1))
    conn = db.connect()
    try:
        latest = {
            box: conn.execute(
                "SELECT MAX(message_id) FROM messages WHERE sender_box = ?", (box,)
            ).fetchone()[0]
            for box in ("claude_desktop", "duet")
        }
        assert mail.over_limit(conn, "claude_desktop", latest["claude_desktop"]) is None
        assert mail.over_limit(conn, "duet", latest["duet"]) == (30, 30)
    finally:
        conn.close()


# --- put_file volume ----------------------------------------------------------

UPLOAD_LIMIT = (
    "Error executing tool put_file:"
    " tunnel boxes may store at most 20 files an hour and 100 a day"
)


def seed_audit(
    box_id: str, action: str, count: int, age: timedelta, detail: str = "seeded"
) -> None:
    """Write `count` audit rows for `box_id` and `action`, each `age` old."""
    at = (datetime.now(UTC) - age).isoformat(timespec="milliseconds")
    at = at.replace("+00:00", "Z")
    conn = db.connect()
    try:
        with conn:
            conn.executemany(
                "INSERT INTO audit_log (at, box_id, action, detail)"
                " VALUES (?, ?, ?, ?)",
                [(at, box_id, action, detail)] * count,
            )
    finally:
        conn.close()


def blob_store(home: Path) -> tuple[int, int, list[str]]:
    """Return the blobs and blob_uploads row counts and the files under blobs/."""
    conn = db.connect()
    try:
        stored = conn.execute("SELECT COUNT(*) FROM blobs").fetchone()[0]
        uploads = conn.execute("SELECT COUNT(*) FROM blob_uploads").fetchone()[0]
    finally:
        conn.close()
    folder = home / "blobs"
    files = sorted(path.name for path in folder.iterdir()) if folder.exists() else []
    return stored, uploads, files


async def put_refused(session: ClientSession, **arguments: str) -> None:
    arguments.setdefault("filename", "f.txt")
    arguments.setdefault("media_type", "text/plain")
    arguments.setdefault("content", "a file")
    result = await session.call_tool("put_file", arguments)
    assert result.isError
    assert text_of(result) == UPLOAD_LIMIT


@pytest.mark.anyio
async def test_a_tunnel_box_at_the_hour_limit_stores_nothing(doors, postoffice_home):
    seed_audit("duet", "put_file", 20, timedelta(minutes=30))
    before = audit_entries()
    store = blob_store(postoffice_home)
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put_refused(session)
        # Refused before decoding: bad base64 gets the limit text too.
        await put_refused(session, content="not base64!", encoding="base64")
    new = audit_entries()[len(before) :]
    assert new == [("duet", "put_file_rejected", None, "rule=hour_limit")]
    assert len(rows("put_file")) == 20
    assert blob_store(postoffice_home) == store


@pytest.mark.anyio
async def test_the_20th_upload_in_an_hour_is_stored_and_the_21st_refused(doors):
    seed_audit("duet", "put_file", 19, timedelta(minutes=30))
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        stored = await call(
            session,
            "put_file",
            {"filename": "f.txt", "media_type": "text/plain", "content": "twentieth"},
        )
        assert stored["size_bytes"] == len("twentieth")
        await put_refused(session)
    blob_id = stored["blob_id"]
    assert rows("put_file")[-1] == ("duet", "put_file", None, f"blob={blob_id}")
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, "rule=hour_limit")
    ]


@pytest.mark.anyio
async def test_the_100th_upload_in_a_day_is_stored_and_the_101st_refused(doors):
    seed_audit("duet", "put_file", 99, timedelta(hours=2))
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put(session, "text/plain", "hundredth")
        await put_refused(session)
    assert len(rows("put_file")) == 100
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, "rule=day_limit")
    ]


@pytest.mark.anyio
async def test_uploads_count_only_inside_the_hour_and_the_day(doors):
    seed_audit("duet", "put_file", 200, timedelta(hours=25))
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put(session, "text/plain", "old rows are not counted")
        seed_audit("duet", "put_file", 25, timedelta(minutes=61))
        seed_audit("duet", "put_file", 24, timedelta(hours=23))
        await put(session, "text/plain", "day rows count toward the day only")
    assert rows("put_file_rejected") == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("seeded", "age", "rule"),
    [(20, timedelta(minutes=30), "hour_limit"), (100, timedelta(hours=2), "day_limit")],
)
async def test_upload_limits_apply_while_the_counter_is_open(doors, seeded, age, rule):
    open_counter()
    seed_audit("duet", "put_file", seeded, age)
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put_refused(session)
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, f"rule={rule}")
    ]
    assert len(rows("put_file")) == seeded


@pytest.mark.anyio
async def test_upload_limit_rows_coalesce_per_rule(doors):
    seed_audit("duet", "put_file", 20, timedelta(minutes=30))
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put_refused(session)
        await put_refused(session)
        doors.clock.now += server.REJECTION_WINDOW_SECONDS
        await put_refused(session)
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, "rule=hour_limit"),
        ("duet", "put_file_rejected", None, "rule=hour_limit suppressed=1"),
    ]


@pytest.mark.anyio
async def test_twenty_identical_uploads_reach_the_hour_limit(doors):
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        blob_ids = {await put(session, "text/plain", "same") for _ in range(20)}
        await put_refused(session, content="same")
    assert len(blob_ids) == 1
    assert len(rows("put_file")) == 20
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, "rule=hour_limit")
    ]


@pytest.mark.anyio
async def test_only_the_boxes_own_stored_uploads_count(doors):
    seed_audit("duet", "put_file_rejected", 25, timedelta(minutes=10))
    seed_audit("claude_code", "put_file", 25, timedelta(minutes=10))
    seed_audit("duet", "send", 25, timedelta(minutes=10))
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put(session, "text/plain", "still allowed")
    assert rows("put_file")[-1][0] == "duet"


@pytest.mark.anyio
async def test_internal_uploads_are_not_limited(doors):
    seed_audit("claude_desktop", "put_file", 150, timedelta(minutes=10))
    async with mcp_session(doors.internal, issue("claude_desktop")) as (session, _):
        for number in range(25):
            await put(session, "text/plain", f"file {number}")
    assert len(rows("put_file")) == 175
    assert rows("put_file_rejected") == []


@pytest.mark.anyio
async def test_the_door_is_read_at_upload_time(doors):
    async with mcp_session(doors.internal, issue("claude_desktop")) as (session, _):
        for number in range(20):
            await put(session, "text/plain", f"file {number}")
    admin("set-door", "claude_desktop", "tunnel")
    async with mcp_session(doors.tunnel, issue("claude_desktop")) as (session, _):
        await put_refused(session)
    assert rows("put_file_rejected") == [
        ("claude_desktop", "put_file_rejected", None, "rule=hour_limit")
    ]


CONCURRENT_APPS = 8
BUSY = "Error executing tool put_file: the post office is busy; try the upload again"


async def put_concurrently(
    home: Path, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> list[CallToolResult]:
    """Fire one duet put_file through each of CONCURRENT_APPS tunnel apps at once.

    check_put_limit sleeps after counting, so without the write lock every
    upload would pass the same count before any of them stored.
    """
    count = mail.check_put_limit

    def slow_count(conn: sqlite3.Connection, box_id: str) -> None:
        count(conn, box_id)
        time.sleep(0.2)

    monkeypatch.setattr(mail, "check_put_limit", slow_count)
    token = issue("duet")
    results: list[CallToolResult] = []

    async def upload(session: ClientSession, number: int) -> None:
        arguments = {
            "filename": "f.txt",
            "media_type": "text/plain",
            "content": f"upload {number}",
        }
        results.append(await session.call_tool("put_file", arguments))

    with ExitStack() as apps:
        urls = [
            apps.enter_context(serve(server.create_app(home, clock, door="tunnel")))
            for _ in range(CONCURRENT_APPS)
        ]
        async with AsyncExitStack() as sessions:
            opened = [
                (await sessions.enter_async_context(mcp_session(url, token)))[0]
                for url in urls
            ]
            with anyio.fail_after(10):
                async with anyio.create_task_group() as group:
                    for number, session in enumerate(opened):
                        group.start_soon(upload, session, number)
    return results


def assert_one_stored(results: list[CallToolResult]) -> None:
    refused = [text_of(result) for result in results if result.isError]
    assert len(results) == CONCURRENT_APPS
    assert refused == [UPLOAD_LIMIT] * (CONCURRENT_APPS - 1)


@pytest.mark.anyio
async def test_concurrent_uploads_at_the_hour_limit_store_one(
    doors, postoffice_home, monkeypatch
):
    seed_audit("duet", "put_file", 19, timedelta(minutes=30))
    stored = blob_store(postoffice_home)[0]
    assert_one_stored(await put_concurrently(postoffice_home, doors.clock, monkeypatch))
    assert len(rows("put_file")) == 20
    assert blob_store(postoffice_home)[0] == stored + 1
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, "rule=hour_limit")
    ] * (CONCURRENT_APPS - 1)


@pytest.mark.anyio
async def test_concurrent_uploads_at_the_day_limit_store_one(
    doors, postoffice_home, monkeypatch
):
    seed_audit("duet", "put_file", 99, timedelta(hours=2))
    stored = blob_store(postoffice_home)[0]
    assert_one_stored(await put_concurrently(postoffice_home, doors.clock, monkeypatch))
    assert len(rows("put_file")) == 100
    assert blob_store(postoffice_home)[0] == stored + 1
    assert rows("put_file_rejected") == [
        ("duet", "put_file_rejected", None, "rule=day_limit")
    ] * (CONCURRENT_APPS - 1)


@pytest.mark.anyio
async def test_only_tunnel_uploads_count_under_the_write_lock(doors, monkeypatch):
    count = mail.check_put_limit
    locked: list[bool] = []

    def spy(conn: sqlite3.Connection, box_id: str) -> None:
        locked.append(conn.in_transaction)
        count(conn, box_id)

    monkeypatch.setattr(mail, "check_put_limit", spy)
    async with mcp_session(doors.internal, issue("claude_desktop")) as (session, _):
        await put(session, "text/plain", "internal")
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        await put(session, "text/plain", "tunnel")
    assert locked == [False, True]


@pytest.mark.anyio
async def test_a_tunnel_upload_that_cannot_get_the_lock_is_busy(
    doors, postoffice_home, monkeypatch
):
    connect = db.connect
    holder: list[sqlite3.Connection] = []

    def busy_connect(home: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
        """Open with a 0.1 s busy timeout; the tool's open also locks the store."""
        conn = connect(home)
        conn.execute("PRAGMA busy_timeout = 100")
        if not holder and request_ctx.get(None) is not None:
            other = sqlite3.connect(
                postoffice_home / "postoffice.db", check_same_thread=False
            )
            other.execute("BEGIN IMMEDIATE")
            holder.append(other)
        return conn

    before = audit_entries()
    store = blob_store(postoffice_home)
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        try:
            with monkeypatch.context() as patch:
                patch.setattr(db, "connect", busy_connect)
                result = await session.call_tool(
                    "put_file",
                    {"filename": "f.txt", "media_type": "text/plain", "content": "x"},
                )
        finally:
            for other in holder:
                other.rollback()
                other.close()
    assert len(holder) == 1
    assert result.isError
    assert text_of(result) == BUSY
    assert audit_entries() == before
    assert blob_store(postoffice_home) == store


# --- internal unchanged -------------------------------------------------------


@pytest.mark.anyio
async def test_internal_box_with_an_empty_list_is_unaffected(doors):
    async with mcp_session(doors.internal, issue("claude_desktop")) as (session, _):
        yaml = await put(session, "application/yaml", "a: 1\n", "f.yaml")
        big = await put(session, "text/plain", "a" * (2 * MiB))
        letters = [
            await sent(session, to=to, parts=[{"text": "x"}])
            for to in ("claude_code", "troy", "duet", "claude_desktop")
        ]
        letters += [
            await sent(session, to=["claude_code", "troy"], parts=[{"text": "x"}]),
            await sent(session, kind="admin", parts=[{"text": "x"}]),
            await sent(session, parts=[{"text": "a" * 40960}]),
            await sent(session, parts=[blob(yaml)]),
            await sent(session, parts=[blob(big)]),
            await sent(session, parts=[blob(yaml, mediaType="application/zip")]),
        ]
        letters += [await sent(session, parts=[{"text": "x"}]) for _ in range(25)]
    assert len(rows("send")) == len(letters) == 35
    for message_id in letters:
        assert delivered_to(message_id)
    assert rows("send_rejected") == []
    assert over_limit_rows() == []
