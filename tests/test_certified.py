"""Certified mail: held sends screened before delivery, hidden until released.

Each server test runs both listeners from `test_doors` over the temporary
home, with `duet` on the tunnel door, and the stub model and rules file from
`test_postmaster` where a test screens. Release and reject run through
`admin`, the CLI and the window, with a PIN set in the temporary store.
"""

import getpass
import io
import json
import logging
import re
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from postoffice import (
    admin,
    alerts,
    cli,
    counter,
    db,
    hook,
    ids,
    mail,
    pin,
    postmaster,
    screener,
    server,
    window,
)
from tests import test_postmaster
from tests.helpers import (
    audit_entries,
    audit_rows,
    call,
    execute,
    free_port,
    issue,
    mcp_session,
    text_of,
)
from tests.test_alerts import LINE_KEYS, Command
from tests.test_doors import Doors, doors, open_counter
from tests.test_doors import admin as run_admin
from tests.test_events import Stream, send_as, subscribe
from tests.test_pin import Prompts
from tests.test_postmaster import verdict
from tests.test_window_send import admitted, csrf_of, guarded

# The fixtures used here, from their own modules.
model = test_postmaster.model
rules = test_postmaster.rules
__all__ = ["doors"]

RIGHT = "4826"
WRONG = "7391"
REASON = "It asks for a password."
NOT_FOUND = "Error executing tool {}: message not found"
STATES = ["certified", "rejected", "released"]
LOCKED = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")
HELD_SQL = "SELECT message_id FROM screenings WHERE status = 'certified'"


# --- helpers --------------------------------------------------------------------


def query(sql: str, params: tuple[object, ...] = ()) -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def screening(message_id: str) -> Any:
    """Return (status, rules, reason, decided_by), or None without a row."""
    found = query(
        "SELECT status, rules, reason, decided_by FROM screenings WHERE message_id = ?",
        (message_id,),
    )
    if not found:
        return None
    status, rules_json, reason, decided_by = found[0]
    return (
        status,
        [] if rules_json is None else json.loads(rules_json),
        reason,
        decided_by,
    )


def entries(action: str, message_id: str | None = None) -> list[Any]:
    return [
        row
        for row in audit_entries()
        if row[1] == action and (message_id is None or row[2] == message_id)
    ]


def notified(message_id: str) -> list[Any]:
    return [
        row[0]
        for row in query(
            "SELECT notified_at FROM deliveries WHERE message_id = ?", (message_id,)
        )
    ]


def set_pin(value: str = RIGHT) -> None:
    conn = db.connect()
    try:
        with conn:
            pin.set_pin(conn, value)
    finally:
        conn.close()


def decide(message_id: str, state: str) -> None:
    """Leave a Certified letter `certified`, or reject or release it."""
    if state == "certified":
        return
    conn = db.connect()
    try:
        if state == "rejected":
            admin.reject_certified(conn, message_id)
        else:
            with conn:
                pin.set_pin(conn, RIGHT)
            admin.release_certified(conn, message_id, RIGHT)
    finally:
        conn.close()
    assert screening(message_id)[0] == state


async def send_tunnel(
    doors: Doors, box: str = "duet", **arguments: Any
) -> dict[str, Any]:
    """Send through the tunnel listener as `box`; return the structured result."""
    arguments.setdefault("to", "claude_code")
    arguments.setdefault("summary", "tunnel letter")
    arguments.setdefault("parts", [{"text": "hello"}])
    async with mcp_session(doors.tunnel, issue(box)) as (session, _):
        return await call(session, "send", arguments)


async def held_letter(doors: Doors, state: str, **arguments: Any) -> dict[str, Any]:
    """A duet letter to claude_code, Certified (the postmaster is off), then decided."""
    sent = await send_tunnel(doors, **arguments)
    assert sent["certified"] is True
    decide(sent["message_id"], state)
    return sent


async def refused_like_unknown(
    session: ClientSession, tool: str, key: str, value: str, **extra: Any
) -> None:
    """Assert `tool` answers `value` exactly as it answers an unknown id."""
    for given in (value, ids.new_ulid()):
        result = await session.call_tool(tool, {key: given, **extra})
        assert result.isError
        assert text_of(result) == NOT_FOUND.format(tool)


async def next_event(stream: Stream) -> dict[str, Any]:
    return await stream.event()


# --- one shared hiding condition, per read path -----------------------------------


def test_the_shared_condition_is_one_fragment():
    assert mail.NOT_HELD == (
        "NOT EXISTS (SELECT 1 FROM screenings s WHERE s.message_id = m.message_id"
        " AND s.status IN ('certified', 'rejected'))"
    )
    assert mail.NOT_HELD in mail.DELIVERED_TO
    assert mail.NOT_HELD in window.MAIL_SQL
    source = (Path(mail.__file__)).read_text()
    assert source.count("('certified', 'rejected')") == 1


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_check_box(doors, state):
    sent = await held_letter(doors, state)
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*", "include_read": True})
    found = [header["message_id"] for header in listed["messages"]]
    assert (sent["message_id"] in found) is (state == "released")


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_read(doors, state):
    sent = await held_letter(doors, state)
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        if state == "released":
            opened = await call(session, "read", {"message_id": sent["message_id"]})
            assert opened["message_id"] == sent["message_id"]
        else:
            await refused_like_unknown(
                session, "read", "message_id", sent["message_id"]
            )
    read_at = query(
        "SELECT read_at FROM deliveries WHERE message_id = ?", (sent["message_id"],)
    )
    assert (read_at[0][0] is not None) is (state == "released")


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_ack(doors, state):
    sent = await held_letter(doors, state)
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        if state == "released":
            assert await call(session, "ack", {"message_id": sent["message_id"]}) == {
                "ok": True
            }
        else:
            await refused_like_unknown(session, "ack", "message_id", sent["message_id"])


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_get_thread(doors, state):
    sent = await held_letter(doors, state)
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        if state == "released":
            thread = await call(session, "get_thread", {"thread_id": sent["thread_id"]})
            assert [m["message_id"] for m in thread["messages"]] == [sent["message_id"]]
        else:
            await refused_like_unknown(
                session, "get_thread", "thread_id", sent["thread_id"]
            )
    # The sender still sees its own letter.
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        thread = await call(session, "get_thread", {"thread_id": sent["thread_id"]})
    assert [m["message_id"] for m in thread["messages"]] == [sent["message_id"]]


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_get_file(doors, state):
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        stored = await call(
            session,
            "put_file",
            {"filename": "n.txt", "media_type": "text/plain", "content": "only here"},
        )
    blob = stored["blob_id"]
    await held_letter(doors, state, parts=[{"url": f"blob:sha256:{blob}"}])
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        if state == "released":
            fetched = await call(session, "get_file", {"blob_id": blob})
            assert fetched["content"] == "only here"
        else:
            result = await session.call_tool("get_file", {"blob_id": blob})
            assert result.isError
            assert text_of(result) == NOT_FOUND.format("get_file")


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_send_in_reply_to(doors, state):
    sent = await held_letter(doors, state)
    reply = {"to": "troy", "summary": "re", "parts": [{"text": "x"}]}
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        if state == "released":
            answered = await call(
                session, "send", {**reply, "in_reply_to": sent["message_id"]}
            )
            assert answered["thread_id"] == sent["thread_id"]
        else:
            await refused_like_unknown(
                session, "send", "in_reply_to", sent["message_id"], **reply
            )
            result = await session.call_tool(
                "send", {**reply, "thread_id": sent["thread_id"]}
            )
            assert text_of(result) == NOT_FOUND.format("send")


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_events_replay(doors, state):
    sent = await held_letter(doors, state)
    async with subscribe(doors.internal, issue("claude_code")) as stream:
        marker = await send_as(
            doors.internal, "troy", {"to": "claude_code", "summary": "m"}
        )
        first = await next_event(stream)
        if state == "released":
            assert first["message_id"] == sent["message_id"]
            assert (await next_event(stream))["message_id"] == marker
        else:
            assert first["message_id"] == marker
    assert (notified(sent["message_id"])[0] is not None) is (state == "released")
    replays = entries("notify", sent["message_id"])
    assert len(replays) == (1 if state == "released" else 0)


@pytest.mark.anyio
async def test_live_push_skips_a_held_letter(doors, model, rules):
    # claude_desktop on the tunnel door too, so a stream on that listener
    # would get duet's letters live.
    run_admin("set-door", "claude_desktop", "tunnel")
    run_admin("allow-recipient", "duet", "claude_desktop")
    async with subscribe(doors.tunnel, issue("claude_desktop")) as stream:
        model.answer(verdict("flag", ["R1"], REASON))
        flagged = await send_tunnel(doors, to="claude_desktop")
        model.answer(verdict())
        clear = await send_tunnel(doors, to="claude_desktop")
        assert flagged["certified"] is True
        assert "certified" not in clear
        assert (await next_event(stream))["message_id"] == clear["message_id"]
    assert notified(flagged["message_id"]) == [None]


@pytest.mark.parametrize("state", STATES)
def test_live_publish_events(conn, state):
    message_id = mail.send(
        conn, "claude_desktop", to="claude_code", summary="s", parts=[{"text": "x"}]
    )["message_id"]
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status) VALUES (?, 'certified')",
            (message_id,),
        )
    decide(message_id, state)
    published = mail.message_events(conn, message_id)
    assert len(published) == (1 if state == "released" else 0)
    pending = mail.pending_events(conn, "claude_code", None)
    assert [e["message_id"] for e in pending] == (
        [message_id] if state == "released" else []
    )


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_session_start_hook(doors, state, monkeypatch, tmp_path):
    sent = await held_letter(doors, state)
    monkeypatch.setenv("POSTOFFICE_TOKEN", issue("claude_code"))
    monkeypatch.setenv("POSTOFFICE_URL", f"{doors.internal}/mcp")
    data = json.dumps({"cwd": str(tmp_path), "hook_event_name": "SessionStart"})
    output = await anyio.to_thread.run_sync(hook.run, data.encode())
    if state == "released":
        assert output is not None and sent["message_id"] in output
    else:
        assert output is None


@pytest.mark.anyio
@pytest.mark.parametrize("state", STATES)
async def test_window_mail(doors, state, postoffice_home):
    sent = await held_letter(doors, state)
    with admitted(postoffice_home, f"{doors.internal}/mcp") as client:
        rows = client.get("/api/mail").json()
        shown = client.get(f"/api/messages/{sent['message_id']}")
    assert (sent["message_id"] in [row["message_id"] for row in rows]) is (
        state == "released"
    )
    # The letter view is unchanged.
    assert shown.status_code == 200
    assert shown.json()["screening"]["status"] == state


# --- held sends through a real server -------------------------------------------


def certified_rows(message_id: str) -> list[Any]:
    return [row[3] for row in entries("postmaster_certified", message_id)]


def alert_rows(message_id: str) -> list[Any]:
    return [row[3] for row in entries("postmaster_alert", message_id)]


@pytest.mark.anyio
async def test_a_flagged_tunnel_letter_is_certified(doors, model, rules, monkeypatch):
    stub = Command(Path(rules).parent)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    model.answer(verdict("flag", ["R1"], REASON))
    sent = await send_tunnel(doors, summary="zebra summary")
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert set(sent) == {"message_id", "thread_id", "recipients", "certified"}
    assert screening(message_id) == ("certified", ["R1"], REASON, None)
    assert notified(message_id) == [None]
    assert certified_rows(message_id) == ["cause=flagged rules=R1"]
    assert alert_rows(message_id) == ["event=certified rules=R1"]
    assert entries("postmaster_certified", message_id)[0][0] is None
    assert len(model.requests) == 1
    with anyio.fail_after(10):
        while not stub.runs():
            await anyio.sleep(0.05)
    [line] = stub.lines()
    assert set(line) == LINE_KEYS
    assert line == {
        "event": "certified",
        "message_id": message_id,
        "sender": "duet",
        "recipients": ["claude_code"],
        "kind": "note",
        "repo": None,
        "rules": ["R1"],
        "count": 1,
    }
    assert "zebra" not in stub.runs()[0]["stdin"]


@pytest.mark.anyio
async def test_internal_to_tunnel_mail_is_held(doors, model, rules):
    model.answer(verdict("flag", ["R1"], REASON))
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "duet", "summary": "creds?", "parts": [{"text": "x"}]},
        )
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert screening(message_id) == ("certified", ["R1"], REASON, None)
    assert certified_rows(message_id) == ["cause=flagged rules=R1"]
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*"})
        assert listed["messages"] == []
        await refused_like_unknown(session, "read", "message_id", message_id)
        await refused_like_unknown(session, "ack", "message_id", message_id)
    marker = await send_as(doors.internal, "troy", {"to": "duet", "summary": "m"})
    async with subscribe(doors.tunnel, issue("duet")) as stream:
        assert (await next_event(stream))["message_id"] == marker


@pytest.mark.anyio
async def test_troy_letters_to_a_tunnel_box_go_straight_through(doors, model, rules):
    model.answer(verdict("flag", ["R1"], REASON))
    sent = await send_as(doors.internal, "troy", {"to": "duet", "summary": "hi"})
    async with mcp_session(doors.internal, issue("troy")) as (session, _):
        result = await call(
            session,
            "send",
            {"to": "duet", "summary": "again", "parts": [{"text": "x"}]},
        )
    assert "certified" not in result
    for message_id in (sent, result["message_id"]):
        assert certified_rows(message_id) == []
    async with mcp_session(doors.tunnel, issue("duet")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*"})
    assert {h["message_id"] for h in listed["messages"]} == {
        sent,
        result["message_id"],
    }
    # Screened after delivery like any internal letter, never Certified.
    with anyio.fail_after(10):
        while screening(sent) is None or screening(sent)[0] == "queued":
            await anyio.sleep(0.02)
    assert screening(sent)[0] == "flagged"


@pytest.mark.anyio
async def test_troy_letters_go_through_with_the_postmaster_off(doors):
    sent = await send_as(doors.internal, "troy", {"to": "duet", "summary": "hi"})
    assert screening(sent) is None
    async with subscribe(doors.tunnel, issue("duet")) as stream:
        assert (await next_event(stream))["message_id"] == sent


@pytest.mark.anyio
async def test_model_down_holds_tunnel_mail_but_not_internal_mail(
    doors, rules, monkeypatch
):
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_URL", f"http://127.0.0.1:{free_port()}/")
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_MODEL", test_postmaster.CONFIGURED_MODEL)
    sent = await send_tunnel(doors)
    assert sent["certified"] is True
    assert screening(sent["message_id"]) == (
        "certified",
        [],
        postmaster.NOT_REACHABLE,
        None,
    )
    assert certified_rows(sent["message_id"]) == ["cause=unscreened rules="]
    assert alert_rows(sent["message_id"]) == ["event=certified rules="]
    async with subscribe(doors.internal, issue("claude_code")) as stream:
        async with mcp_session(doors.internal, issue("claude_desktop")) as (session, _):
            internal = await call(
                session,
                "send",
                {"to": "claude_code", "summary": "s", "parts": [{"text": "x"}]},
            )
        assert "certified" not in internal
        assert (await next_event(stream))["message_id"] == internal["message_id"]
    with anyio.fail_after(10):
        while screening(internal["message_id"])[0] == "queued":
            await anyio.sleep(0.02)
    assert screening(internal["message_id"])[:3] == (
        "unscreened",
        [],
        postmaster.NOT_REACHABLE,
    )
    assert certified_rows(internal["message_id"]) == []


@pytest.mark.anyio
async def test_postmaster_off_holds_tunnel_mail(doors):
    sent = await send_tunnel(doors)
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert screening(message_id) == ("certified", [], "postmaster off", None)
    assert certified_rows(message_id) == ["cause=unscreened rules="]
    assert alert_rows(message_id) == ["event=certified rules="]
    assert notified(message_id) == [None]
    assert entries("postmaster_screen", message_id) == []


@pytest.mark.anyio
async def test_a_refused_configuration_counts_as_off(doors, model, rules, monkeypatch):
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_MODEL", "gemma:cloud")
    sent = await send_tunnel(doors)
    assert screening(sent["message_id"])[2] == "postmaster off"
    assert model.requests == []


@pytest.mark.anyio
async def test_a_clear_held_letter_is_delivered_as_today(doors, model, rules):
    run_admin("set-door", "claude_desktop", "tunnel")
    run_admin("allow-recipient", "duet", "claude_desktop")
    async with subscribe(doors.tunnel, issue("claude_desktop")) as stream:
        sent = await send_tunnel(doors, to="claude_desktop")
        assert set(sent) == {"message_id", "thread_id", "recipients"}
        event = await next_event(stream)
        assert event["message_id"] == sent["message_id"]
        marker = await send_tunnel(doors, to="claude_desktop", summary="m")
        assert (await next_event(stream))["message_id"] == marker["message_id"]
    message_id = sent["message_id"]
    assert screening(message_id)[0] == "clear"
    assert len(entries("notify", message_id)) == 1
    assert certified_rows(message_id) == alert_rows(message_id) == []
    async with mcp_session(doors.tunnel, issue("claude_desktop")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*"})
    assert message_id in [h["message_id"] for h in listed["messages"]]


@pytest.mark.anyio
async def test_a_screening_that_raises_is_certified(doors, model, rules, monkeypatch):
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("zebra-secret-error")

    monkeypatch.setattr(postmaster, "screen", broken)
    sent = await send_tunnel(doors)
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert screening(message_id) == ("certified", [], "screening failed", None)
    assert certified_rows(message_id) == ["cause=unscreened rules="]
    assert alert_rows(message_id) == ["event=certified rules="]
    assert notified(message_id) == [None]
    assert "zebra" not in json.dumps(audit_rows())


@pytest.mark.anyio
async def test_a_letter_released_during_screening_writes_nothing_more(
    doors, model, rules
):
    gate = anyio.Event()
    model.gate = threading.Event()
    set_pin()

    def release(message_id: str) -> None:
        conn = db.connect()
        try:
            admin.release_certified(conn, message_id, RIGHT)
        finally:
            conn.close()

    async def release_when_asked() -> None:
        with anyio.fail_after(10):
            while not model.requests:
                await anyio.sleep(0.02)
        [held] = query("SELECT message_id FROM screenings")
        await anyio.to_thread.run_sync(release, held[0])
        assert model.gate is not None
        model.gate.set()
        gate.set()

    async with anyio.create_task_group() as group:
        group.start_soon(release_when_asked)
        sent = await send_tunnel(doors)
    assert gate.is_set()
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert screening(message_id) == ("released", [], None, "troy")
    assert certified_rows(message_id) == alert_rows(message_id) == []
    assert entries("postmaster_screen", message_id) == []


@pytest.mark.anyio
async def test_held_screening_runs_at_most_its_limit_at_once(doors, model, rules):
    limit = screener.HELD_SCREENING_THREADS
    count = limit + 2
    model.gate = threading.Event()
    duet = issue("duet")
    claude_code = issue("claude_code")
    results: list[dict[str, Any]] = []

    async def send_one(n: int) -> None:
        arguments = {
            "to": "claude_code",
            "summary": f"held {n}",
            "parts": [{"text": "hello"}],
        }
        async with mcp_session(doors.tunnel, duet) as (session, _):
            results.append(await call(session, "send", arguments))

    async def flood_while_gated() -> None:
        with anyio.fail_after(10):
            while len(model.requests) < limit or len(query(HELD_SQL)) < count:
                await anyio.sleep(0.02)
        await anyio.sleep(0.5)
        assert len(model.requests) == limit
        held = {row[0] for row in query(HELD_SQL)}
        assert len(held) == count
        async with mcp_session(doors.internal, claude_code) as (session, _):
            with anyio.fail_after(2):
                assert (await call(session, "whoami"))["box_id"] == "claude_code"
            with anyio.fail_after(2):
                listed = await call(session, "check_box", {"repo": "*"})
        assert held.isdisjoint(h["message_id"] for h in listed["messages"])
        assert len(model.requests) == limit
        assert model.gate is not None
        model.gate.set()

    async with anyio.create_task_group() as group:
        group.start_soon(flood_while_gated)
        for n in range(count):
            group.start_soon(send_one, n)
    assert len(results) == count
    assert len(model.requests) == count
    for result in results:
        assert "certified" not in result
        assert screening(result["message_id"])[0] == "clear"
    async with mcp_session(doors.internal, claude_code) as (session, _):
        listed = await call(session, "check_box", {"repo": "*"})
    assert {r["message_id"] for r in results} <= {
        h["message_id"] for h in listed["messages"]
    }


# --- the open counter -------------------------------------------------------------


def close_or_expire(how: str) -> None:
    """Close the open counter, or leave its row with a time already past."""
    if how == "closed":
        conn = db.connect()
        try:
            with conn:
                assert counter.close_counter(conn) is True
        finally:
            conn.close()
    else:
        execute(
            "UPDATE settings SET value = ? WHERE key = ?",
            ("2026-01-01T00:00:00.000Z", counter.COUNTER_KEY),
        )


def listed_to(message_id: str, box: str) -> bool:
    found = query(
        "SELECT 1 FROM deliveries d JOIN messages m USING (message_id)"
        f" WHERE d.message_id = ? AND d.recipient_box = ? AND {mail.NOT_HELD}",
        (message_id, box),
    )
    return bool(found)


# Who sends to whom through which listener, and whether the recipient's
# stream is on the sender's listener (live) or the other one (replay).
OPEN_CASES = {
    "tunnel_sender": ("duet", "claude_code", False),
    "tunnel_recipient": ("claude_desktop", "duet", False),
    "both_tunnel_live": ("duet", "claude_desktop", True),
}


def url_of(doors: Doors, box: str) -> str:
    return doors.tunnel if box == "duet" else doors.internal


@pytest.mark.anyio
@pytest.mark.parametrize("case", list(OPEN_CASES))
async def test_an_open_counter_delivers_tunnel_mail_at_once(doors, model, rules, case):
    sender, recipient, live = OPEN_CASES[case]
    if live:
        run_admin("set-door", "claude_desktop", "tunnel")
        run_admin("allow-recipient", "duet", "claude_desktop")
    sender_url = url_of(doors, sender) if not live else doors.tunnel
    recipient_url = url_of(doors, recipient) if not live else doors.tunnel
    open_counter()
    # Every model answer waits, so a send held for screening could not return.
    model.gate = threading.Event()
    arguments = {"to": recipient, "summary": "s", "parts": [{"text": "x"}]}
    try:

        async def send() -> dict[str, Any]:
            with anyio.fail_after(10):
                async with mcp_session(sender_url, issue(sender)) as (session, _):
                    return await call(session, "send", arguments)

        if live:
            async with subscribe(recipient_url, issue(recipient)) as stream:
                sent = await send()
                event = await next_event(stream)
        else:
            sent = await send()
            async with subscribe(recipient_url, issue(recipient)) as stream:
                event = await next_event(stream)
        message_id = sent["message_id"]
        assert set(sent) == {"message_id", "thread_id", "recipients"}
        assert event["message_id"] == message_id
        assert screening(message_id)[0] == "queued"
        assert certified_rows(message_id) == alert_rows(message_id) == []
        async with mcp_session(recipient_url, issue(recipient)) as (session, _):
            listed = await call(session, "check_box", {"repo": "*"})
        assert message_id in [h["message_id"] for h in listed["messages"]]
    finally:
        model.gate.set()
    # Screened after delivery, like internal mail.
    with anyio.fail_after(10):
        while screening(message_id)[0] == "queued":
            await anyio.sleep(0.02)
    assert screening(message_id)[0] == "clear"
    assert certified_rows(message_id) == []


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["tunnel_sender", "tunnel_recipient"])
async def test_an_open_counter_with_the_postmaster_off_delivers(doors, case):
    sender, recipient, _ = OPEN_CASES[case]
    open_counter()
    sent = await send_as(
        url_of(doors, sender), sender, {"to": recipient, "summary": "s"}
    )
    assert screening(sent) is None
    assert listed_to(sent, recipient)
    async with subscribe(url_of(doors, recipient), issue(recipient)) as stream:
        assert (await next_event(stream))["message_id"] == sent
    assert certified_rows(sent) == []


@pytest.mark.anyio
async def test_a_certified_letter_stays_certified_when_the_counter_opens(doors):
    sent = await held_letter(doors, "certified")
    message_id = sent["message_id"]
    open_counter()
    assert screening(message_id)[0] == "certified"
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        listed = await call(session, "check_box", {"repo": "*", "include_read": True})
        await refused_like_unknown(session, "read", "message_id", message_id)
    assert listed["messages"] == []


@pytest.mark.anyio
@pytest.mark.parametrize("how", ["closed", "expired"])
async def test_a_closed_or_expired_counter_holds_again(doors, how):
    open_counter()
    close_or_expire(how)
    sent = await send_tunnel(doors)
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert screening(message_id) == ("certified", [], "postmaster off", None)
    assert certified_rows(message_id) == ["cause=unscreened rules="]
    assert alert_rows(message_id) == ["event=certified rules="]
    assert not listed_to(message_id, "claude_code")


@pytest.mark.anyio
@pytest.mark.parametrize("how", ["closed", "expired"])
async def test_a_closed_or_expired_counter_screens_before_delivery(
    doors, model, rules, how
):
    open_counter()
    close_or_expire(how)
    model.answer(verdict("flag", ["R1"], REASON))
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        sent = await call(
            session, "send", {"to": "duet", "summary": "s", "parts": [{"text": "x"}]}
        )
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert len(model.requests) == 1
    assert screening(message_id) == ("certified", ["R1"], REASON, None)
    assert certified_rows(message_id) == ["cause=flagged rules=R1"]


@asynccontextmanager
async def watched_session(
    url: str, token: str, seen: list[httpx.Headers]
) -> AsyncIterator[ClientSession]:
    """An MCP session that keeps every response's headers in `seen`."""

    async def keep(response: httpx.Response) -> None:
        seen.append(response.headers)

    headers = {"Authorization": f"Bearer {token}"}
    async with create_mcp_http_client(headers=headers) as http:
        http.event_hooks["response"].append(keep)
        async with (
            streamable_http_client(f"{url}/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            yield session


async def agent_view(
    doors: Doors, seen: list[httpx.Headers], said: list[Any]
) -> dict[str, Any]:
    """Return the key sets agents see; keep headers in `seen`, values in `said`."""
    letter = {"to": "claude_code", "summary": "s", "parts": [{"text": "x"}]}
    async with subscribe(doors.internal, issue("claude_code")) as stream:
        seen.append(stream.response.headers)
        async with watched_session(
            doors.internal, issue("claude_desktop"), seen
        ) as session:
            internal = await call(session, "send", letter)
        event = await next_event(stream)
    async with watched_session(doors.tunnel, issue("duet"), seen) as session:
        tunnel = await call(session, "send", letter)
    async with watched_session(doors.internal, issue("claude_code"), seen) as session:
        whoami = await call(session, "whoami")
        listed = await call(session, "check_box", {"repo": "*", "include_read": True})
        tools = await session.list_tools()
    said.extend([internal, tunnel, whoami, listed, event])
    said.extend(tool.description for tool in tools.tools)
    assert tunnel["message_id"] in [h["message_id"] for h in listed["messages"]]
    return {
        "send_internal": set(internal),
        "send_tunnel": set(tunnel),
        "whoami": set(whoami),
        "check_box": set(listed),
        "headers": {key for h in listed["messages"] for key in h},
        "event": set(event),
    }


@pytest.mark.anyio
async def test_agents_cannot_see_the_counter(doors, model, rules):
    seen: list[httpx.Headers] = []
    said: list[Any] = []
    open_counter()
    opened = await agent_view(doors, seen, said)
    close_or_expire("closed")
    closed = await agent_view(doors, seen, said)
    assert opened == closed
    assert seen
    for headers in seen:
        for key, value in headers.items():
            assert "counter" not in key.lower()
            assert "counter" not in value.lower()
    for value in said:
        assert "counter" not in json.dumps(value).lower()
    assert "counter" not in server.INSTRUCTIONS.lower()


# --- held sends cancelled before their verdict -----------------------------------


def stored_hold() -> str:
    """A duet letter to claude_code with its hold row, as a held send leaves it."""
    run_admin("add-box", "duet", "--name", "Duet")
    run_admin("set-door", "duet", "tunnel")
    run_admin("allow-recipient", "duet", "claude_code")
    conn = db.connect()
    try:
        with conn:
            message_id = mail.send(
                conn, "duet", to="claude_code", summary="s", parts=[{"text": "x"}]
            )["message_id"]
            assert screener.held(conn, message_id)
            assert screener.hold(conn, message_id, False) is None
    finally:
        conn.close()
    return message_id


def assert_hidden(message_id: str) -> None:
    """Assert claude_code neither lists nor reads the letter, and it is not pushed."""
    conn = db.connect()
    try:
        listed = mail.check_box(conn, "claude_code", None, repo="*")
        assert message_id not in [header["message_id"] for header in listed]
        with pytest.raises(mail.MailError, match="message not found"):
            mail.read(conn, "claude_code", message_id)
    finally:
        conn.close()
    assert notified(message_id) == [None]


def assert_cleaned_up(message_id: str) -> None:
    assert screening(message_id) == ("certified", [], screener.SCREEN_FAILED, None)
    assert certified_rows(message_id) == ["cause=unscreened rules="]
    assert alert_rows(message_id) == ["event=certified rules="]
    assert_hidden(message_id)


async def cancel_held(
    home: Path,
    message_id: str,
    limiter: anyio.CapacityLimiter,
    ready: Any,
) -> list[Any]:
    """Run `screen_held_async`, cancel it once `ready()` is true, and return
    what the code after the awaited call saw (nothing when it was cancelled).
    """
    reached: list[Any] = []
    scope = anyio.CancelScope()

    async def held_send() -> None:
        with scope:
            result = await screener.screen_held_async(home, message_id, limiter)
            reached.append(result)

    with anyio.fail_after(10):
        async with anyio.create_task_group() as group:
            group.start_soon(held_send)
            while not await ready():
                await anyio.sleep(0.02)
            scope.cancel()
    assert scope.cancelled_caught
    return reached


async def waiting_for_a_slot(limiter: anyio.CapacityLimiter) -> Any:
    """Hold every token of `limiter`; return a check that a task waits on it."""
    await limiter.acquire()

    async def waiting() -> bool:
        return limiter.statistics().tasks_waiting == 1

    return waiting


@pytest.mark.anyio
async def test_a_held_send_cancelled_waiting_for_a_slot_is_certified(
    postoffice_home, model, rules
):
    message_id = stored_hold()
    limiter = anyio.CapacityLimiter(1)
    waiting = await waiting_for_a_slot(limiter)
    reached = await cancel_held(postoffice_home, message_id, limiter, waiting)
    limiter.release()
    assert reached == []
    assert model.requests == []
    assert_cleaned_up(message_id)


@pytest.mark.anyio
@pytest.mark.parametrize("late", ["clear", "flag"])
async def test_a_held_send_cancelled_mid_screening_is_certified_and_stays_so(
    postoffice_home, model, rules, monkeypatch, late
):
    message_id = stored_hold()
    model.gate = threading.Event()
    returned = threading.Event()
    screen_held = screener.screen_held

    def recorded(home: Path, held: str) -> Any:
        try:
            return screen_held(home, held)
        finally:
            returned.set()

    monkeypatch.setattr(screener, "screen_held", recorded)

    async def asked() -> bool:
        return bool(model.requests)

    reached = await cancel_held(
        postoffice_home, message_id, anyio.CapacityLimiter(1), asked
    )
    assert reached == []
    assert_cleaned_up(message_id)
    model.answer(verdict(late, ["R1"] if late == "flag" else [], REASON))
    model.gate.set()
    with anyio.fail_after(10):
        while not returned.is_set():
            await anyio.sleep(0.02)
    assert len(model.requests) == 1
    assert entries("postmaster_screen", message_id) == []
    assert_cleaned_up(message_id)


@pytest.mark.anyio
@pytest.mark.parametrize("state", ["released", "rejected"])
async def test_a_letter_decided_while_waiting_gets_nothing_from_the_cleanup(
    postoffice_home, state
):
    message_id = stored_hold()
    limiter = anyio.CapacityLimiter(1)
    waiting = await waiting_for_a_slot(limiter)

    async def decided() -> bool:
        if not await waiting():
            return False
        await anyio.to_thread.run_sync(decide, message_id, state)
        return True

    reached = await cancel_held(postoffice_home, message_id, limiter, decided)
    limiter.release()
    assert reached == []
    assert screening(message_id)[0] == state
    assert screening(message_id)[2] is None
    assert certified_rows(message_id) == alert_rows(message_id) == []


@pytest.mark.anyio
@pytest.mark.parametrize("settled", ["clear", "certified"])
async def test_a_screened_letter_gets_nothing_from_the_cleanup(
    postoffice_home, settled
):
    message_id = stored_hold()
    conn = db.connect()
    try:
        with conn:
            if settled == "clear":
                conn.execute(
                    "UPDATE screenings SET status = 'clear', reason = 'Fine.'"
                    " WHERE message_id = ?",
                    (message_id,),
                )
            else:
                conn.execute(
                    "UPDATE screenings SET rules = '[\"R1\"]', reason = ?"
                    " WHERE message_id = ?",
                    (REASON, message_id),
                )
                screener.certify(conn, message_id, "flagged", ["R1"])
    finally:
        conn.close()
    before = screening(message_id)
    certified_before = certified_rows(message_id)
    alerts_before = alert_rows(message_id)
    limiter = anyio.CapacityLimiter(1)
    waiting = await waiting_for_a_slot(limiter)
    assert await cancel_held(postoffice_home, message_id, limiter, waiting) == []
    limiter.release()
    assert screening(message_id) == before
    assert certified_rows(message_id) == certified_before
    assert alert_rows(message_id) == alerts_before
    assert len(certified_before) == (settled == "certified")


@pytest.mark.anyio
async def test_the_cleanup_hands_its_alert_in_after_the_commit(
    postoffice_home, monkeypatch
):
    message_id = stored_hold()
    seen: list[Any] = []

    def recorder(alert: alerts.Alert) -> None:
        seen.append((alert.event, screening(message_id), certified_rows(message_id)))

    monkeypatch.setattr(alerts, "hand_in", recorder)
    limiter = anyio.CapacityLimiter(1)
    waiting = await waiting_for_a_slot(limiter)
    assert await cancel_held(postoffice_home, message_id, limiter, waiting) == []
    limiter.release()
    assert seen == [
        (
            "certified",
            ("certified", [], screener.SCREEN_FAILED, None),
            ["cause=unscreened rules="],
        )
    ]


def test_a_held_screening_over_a_row_with_a_reason_is_settled(
    postoffice_home, model, rules
):
    message_id = stored_hold()
    conn = db.connect()
    try:
        with conn:
            conn.execute(
                "UPDATE screenings SET reason = ? WHERE message_id = ?",
                (screener.SCREEN_FAILED, message_id),
            )
        with pytest.raises(postmaster.Refused, match=postmaster.SETTLED), conn:
            postmaster.screen(
                conn,
                message_id,
                replaceable=screener.HELD_REPLACEABLE,
                without_reason=True,
            )
    finally:
        conn.close()
    assert model.requests == []
    assert screening(message_id) == ("certified", [], screener.SCREEN_FAILED, None)
    assert entries("postmaster_screen", message_id) == []
    # screen_held, as the abandoned thread runs it, writes nothing either.
    assert screener.screen_held(postoffice_home, message_id) is None
    assert model.requests == []
    assert screening(message_id) == ("certified", [], screener.SCREEN_FAILED, None)
    assert certified_rows(message_id) == alert_rows(message_id) == []
    assert entries("postmaster_screen", message_id) == []


# --- release and reject: admin ---------------------------------------------------


@pytest.fixture
def certified(conn: Any) -> str:
    """A Certified letter stored directly, with a PIN set."""
    message_id = mail.send(
        conn, "claude_desktop", to="claude_code", summary="s", parts=[{"text": "x"}]
    )["message_id"]
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status, rules, reason)"
            " VALUES (?, 'certified', '[\"R1\"]', ?)",
            (message_id, REASON),
        )
        pin.set_pin(conn, RIGHT)
    return message_id


def not_certified(message_id: str) -> str:
    return f"no Certified letter {message_id}"


def test_release_with_the_right_pin(conn, certified):
    admin.release_certified(conn, certified, RIGHT)
    assert screening(certified) == ("released", ["R1"], REASON, "troy")
    assert query(
        "SELECT decided_at IS NOT NULL FROM screenings WHERE message_id = ?",
        (certified,),
    ) == [(1,)]
    assert entries("postmaster_release") == [
        (None, "postmaster_release", certified, "decided_by=troy")
    ]
    assert notified(certified) == [None]
    with pytest.raises(admin.Refused, match=f"^{not_certified(certified)}$"):
        admin.release_certified(conn, certified, RIGHT)


def test_a_wrong_pin_releases_nothing_and_counts(conn, certified):
    with pytest.raises(admin.WrongPin, match="^wrong PIN$"):
        admin.release_certified(conn, certified, WRONG)
    assert screening(certified)[0] == "certified"
    assert [row[3] for row in entries("pin_fail")] == ["failures=1"]
    assert entries("postmaster_release") == []


def test_the_fifth_wrong_pin_locks_and_the_right_one_then_fails(conn, certified):
    for _ in range(4):
        with pytest.raises(admin.WrongPin):
            admin.release_certified(conn, certified, WRONG)
    with pytest.raises(admin.PinLocked) as locked:
        admin.release_certified(conn, certified, WRONG)
    assert LOCKED.fullmatch(locked.value.until)
    assert str(locked.value) == f"PIN entry is locked until {locked.value.until}"
    with pytest.raises(admin.PinLocked):
        admin.release_certified(conn, certified, RIGHT)
    assert screening(certified)[0] == "certified"


def test_release_without_a_pin_is_refused(conn):
    message_id = mail.send(
        conn, "claude_desktop", to="claude_code", summary="s", parts=[{"text": "x"}]
    )["message_id"]
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status) VALUES (?, 'certified')",
            (message_id,),
        )
    with pytest.raises(admin.Refused, match="^Set a release PIN first"):
        admin.release_certified(conn, message_id, RIGHT)
    assert str(pin.NOT_SET) == "Set a release PIN first: postoffice admin set-pin"
    assert screening(message_id)[0] == "certified"


@pytest.mark.parametrize("status", [None, "queued", "clear", "released", "rejected"])
def test_only_a_certified_letter_is_released_or_rejected(conn, certified, status):
    with conn:
        other = mail.send(
            conn, "claude_desktop", to="claude_code", summary="s", parts=[{"text": "x"}]
        )["message_id"]
    if status is not None:
        with conn:
            conn.execute(
                "INSERT INTO screenings (message_id, status) VALUES (?, ?)",
                (other, status),
            )
    before = audit_rows()
    for message_id in (other, "not-an-id", ids.new_ulid()):
        with pytest.raises(admin.Refused, match=f"^{not_certified(message_id)}$"):
            admin.release_certified(conn, message_id, WRONG)
        with pytest.raises(admin.Refused, match=f"^{not_certified(message_id)}$"):
            admin.reject_certified(conn, message_id)
    assert audit_rows() == before


def test_reject(conn, certified):
    admin.reject_certified(conn, certified)
    assert screening(certified) == ("rejected", ["R1"], REASON, "troy")
    assert entries("postmaster_reject") == [
        (None, "postmaster_reject", certified, "decided_by=troy")
    ]
    assert notified(certified) == [None]
    assert mail.message_events(conn, certified) == []


def test_list_certified(conn, certified):
    [letter] = admin.list_certified(conn)
    assert letter == admin.CertifiedLetter(
        certified,
        "claude_desktop",
        ["claude_code"],
        "note",
        None,
        "s",
        ["R1"],
        REASON,
        letter.created_at,
    )
    admin.reject_certified(conn, certified)
    assert admin.list_certified(conn) == []


@pytest.mark.anyio
async def test_after_release_events_replay_once(doors):
    sent = await held_letter(doors, "released")
    for expect_replay in (True, False):
        async with subscribe(doors.internal, issue("claude_code")) as stream:
            marker = await send_as(
                doors.internal, "troy", {"to": "claude_code", "summary": "m"}
            )
            first = await next_event(stream)
            if expect_replay:
                assert first["message_id"] == sent["message_id"]
                first = await next_event(stream)
            assert first["message_id"] == marker
    assert len(entries("notify", sent["message_id"])) == 1


# --- release and reject: CLI -----------------------------------------------------


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(["admin", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "has_terminal", lambda: True)


def typed(monkeypatch: pytest.MonkeyPatch, *answers: str) -> Prompts:
    prompts = Prompts(*answers)
    monkeypatch.setattr(getpass, "getpass", prompts)
    return prompts


def test_cli_lists_certified_letters(capsys, certified):
    code, out, err = run(capsys, "certified")
    assert (code, err) == (0, "")
    [line] = out.splitlines()
    assert list(json.loads(line)) == [
        "message_id",
        "sender",
        "recipients",
        "kind",
        "repo",
        "rules",
        "reason",
    ]
    assert json.loads(line)["rules"] == ["R1"]
    assert ", " not in line
    assert [row[3] for row in entries("admin_certified")] == ["count=1"]


def test_cli_list_escapes_control_characters(capsys, conn, certified):
    with conn:
        conn.execute(
            "UPDATE screenings SET reason = ? WHERE message_id = ?",
            ("bad\x1b[31m é", certified),
        )
    out = run(capsys, "certified")[1]
    assert "\x1b" not in out
    assert "\\u001b" in out and "\\u00e9" in out


def test_cli_list_with_none_prints_nothing(capsys):
    assert run(capsys, "certified") == (0, "", "")
    assert [row[3] for row in entries("admin_certified")] == ["count=0"]


def test_cli_release(capsys, monkeypatch, terminal, certified):
    prompts = typed(monkeypatch, RIGHT)
    assert run(capsys, "release", certified) == (0, f"released {certified}\n", "")
    assert prompts.prompts == ["PIN: "]
    assert screening(certified)[0] == "released"
    assert [row[3] for row in entries("postmaster_release")] == ["decided_by=troy"]


def test_cli_wrong_pin_commits_its_count(capsys, monkeypatch, terminal, certified):
    typed(monkeypatch, WRONG)
    assert run(capsys, "release", certified) == (1, "", "postoffice: wrong PIN\n")
    assert screening(certified)[0] == "certified"
    assert [row[3] for row in entries("pin_fail")] == ["failures=1"]


def test_cli_lockout_text(capsys, monkeypatch, terminal, certified):
    typed(monkeypatch, *[WRONG] * 5)
    for _ in range(4):
        run(capsys, "release", certified)
    code, out, err = run(capsys, "release", certified)
    assert (code, out) == (1, "")
    assert re.fullmatch(r"postoffice: PIN entry is locked until \S+Z\n", err)
    never = typed(monkeypatch)
    assert run(capsys, "release", certified)[2] == err
    assert never.prompts == []
    assert screening(certified)[0] == "certified"


@pytest.mark.parametrize("answer", ["", None])
def test_cli_no_pin_entered(capsys, monkeypatch, terminal, certified, answer):
    if answer is None:

        def ends(prompt: str = "", stream: Any = None) -> str:
            raise EOFError

        monkeypatch.setattr(getpass, "getpass", ends)
    else:
        typed(monkeypatch, answer)
    assert run(capsys, "release", certified) == (1, "", "postoffice: no PIN entered\n")
    assert entries("pin_fail") == []


def test_cli_release_needs_a_terminal(capsys, monkeypatch, certified):
    monkeypatch.setattr(cli, "has_terminal", lambda: False)
    never = typed(monkeypatch)
    assert run(capsys, "release", certified) == (
        1,
        "",
        (
            f"postoffice: release needs a terminal: run postoffice admin release"
            f" {certified} yourself in a terminal\n"
        ),
    )
    assert never.prompts == []


def test_cli_release_order_of_refusals(capsys, monkeypatch, conn):
    monkeypatch.setattr(cli, "has_terminal", lambda: False)
    unknown = ids.new_ulid()
    assert (
        run(capsys, "release", unknown)[2] == f"postoffice: {not_certified(unknown)}\n"
    )
    message_id = mail.send(
        conn, "claude_desktop", to="claude_code", summary="s", parts=[{"text": "x"}]
    )["message_id"]
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status) VALUES (?, 'certified')",
            (message_id,),
        )
    assert run(capsys, "release", message_id)[2] == f"postoffice: {pin.NOT_SET}\n"
    assert entries("pin_fail") == []


@pytest.mark.parametrize(
    ("stdin", "rejected"),
    [
        ("yes\n", True),
        ("  yes  \n", True),
        ("no\n", False),
        ("", False),
        ("Yes", False),
    ],
)
def test_cli_reject_needs_yes(capsys, monkeypatch, certified, stdin, rejected):
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    before = audit_rows()
    code, out, err = run(capsys, "reject", certified)
    prompt = f"Reject {certified}? It will never be delivered. Type yes to reject: "
    if rejected:
        assert (code, out, err) == (0, f"rejected {certified}\n", prompt)
        assert screening(certified)[0] == "rejected"
        assert [row[3] for row in entries("postmaster_reject")] == ["decided_by=troy"]
    else:
        assert (code, out, err) == (1, "", f"{prompt}postoffice: not rejected\n")
        assert screening(certified)[0] == "certified"
        assert audit_rows() == before


def test_cli_reject_refuses_a_letter_that_is_not_certified(capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("yes\n"))
    unknown = ids.new_ulid()
    assert run(capsys, "reject", unknown) == (
        1,
        "",
        f"postoffice: {not_certified(unknown)}\n",
    )


# --- release and reject: window ---------------------------------------------------


@pytest.fixture
def client(postoffice_home: Path) -> Any:
    with admitted(postoffice_home, "http://127.0.0.1:7311/mcp") as admitted_client:
        yield admitted_client


def post(client: Any, path: str, body: Any) -> Any:
    return client.post(path, content=json.dumps(body), headers=guarded(csrf_of(client)))


def release_path(message_id: str) -> str:
    return f"/api/admin/certified/{message_id}/release"


def reject_path(message_id: str) -> str:
    return f"/api/admin/certified/{message_id}/reject"


def test_window_lists_certified_letters(client, certified):
    before = audit_rows()
    response = client.get("/api/admin/certified")
    assert response.status_code == 200
    [letter] = response.json()
    assert letter == {
        "message_id": certified,
        "sender": "claude_desktop",
        "recipients": ["claude_code"],
        "kind": "note",
        "repo": None,
        "summary": "s",
        "rules": ["R1"],
        "reason": REASON,
        "created_at": letter["created_at"],
    }
    assert audit_rows() == before
    client.cookies.clear()
    assert client.get("/api/admin/certified").status_code == 401


def test_window_release_and_the_pin_never_shows(client, certified, caplog):
    caplog.set_level(logging.DEBUG)
    bodies = []
    for value in (WRONG, RIGHT):
        response = post(client, release_path(certified), {"pin": value})
        bodies.append(response.text)
    assert json.loads(bodies[0]) == {"error": "Wrong PIN."}
    assert json.loads(bodies[1]) == {"message_id": certified, "status": "released"}
    assert screening(certified)[0] == "released"
    assert [row[3] for row in entries("postmaster_release")] == [
        "decided_by=troy via=window"
    ]
    assert [row[3] for row in entries("pin_fail")] == ["failures=1"]
    dumped = json.dumps(audit_rows())
    for value in (WRONG, RIGHT):
        assert value not in dumped
        assert all(value not in body for body in bodies)
        assert value not in caplog.text


def test_window_lockout_text(client, certified):
    for _ in range(4):
        assert post(client, release_path(certified), {"pin": WRONG}).json() == {
            "error": "Wrong PIN."
        }
    for value in (WRONG, RIGHT):
        response = post(client, release_path(certified), {"pin": value})
        assert response.status_code == 400
        assert re.fullmatch(r"The PIN is locked until \S+Z\.", response.json()["error"])
    assert screening(certified)[0] == "certified"


def test_window_release_without_a_pin_set(client, conn):
    message_id = mail.send(
        conn, "claude_desktop", to="claude_code", summary="s", parts=[{"text": "x"}]
    )["message_id"]
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status) VALUES (?, 'certified')",
            (message_id,),
        )
    response = post(client, release_path(message_id), {"pin": RIGHT})
    assert (response.status_code, response.json()) == (400, {"error": pin.NOT_SET})


def test_window_refuses_a_letter_that_is_not_certified(client, certified):
    unknown = ids.new_ulid()
    for path in (release_path(unknown), reject_path(unknown)):
        response = post(client, path, {"pin": WRONG})
        assert (response.status_code, response.json()) == (
            400,
            {"error": not_certified(unknown)},
        )
    assert entries("pin_fail") == []


@pytest.mark.parametrize("body", [{}, {"pin": 4826}, {"pin": None}, {"pin": ["4826"]}])
def test_window_release_needs_a_pin_string(client, certified, body, postoffice_home):
    before = audit_rows()
    response = post(client, release_path(certified), body)
    assert (response.status_code, response.json()) == (
        400,
        {"error": "pin must be a string."},
    )
    assert audit_rows() == before


def test_window_reject(client, certified):
    response = post(client, reject_path(certified), {"ignored": True})
    assert (response.status_code, response.json()) == (
        200,
        {"message_id": certified, "status": "rejected"},
    )
    assert [row[3] for row in entries("postmaster_reject")] == [
        "decided_by=troy via=window"
    ]
    assert client.get("/api/admin/certified").json() == []


# --- only the admin decisions write released or rejected --------------------------


def test_only_admin_writes_released_or_rejected():
    source_dir = Path(mail.__file__).parent
    found: dict[str, list[tuple[str, str]]] = {"released": [], "rejected": []}
    for path in sorted(source_dir.rglob("*.py")):
        text = path.read_text()
        for word, places in found.items():
            for match in re.finditer(f"'{word}'", text):
                places.append((path.name, enclosing_function(text, match.start())))
        if path.name in ("postmaster.py", "screener.py"):
            for word in found:
                assert f"'{word}'" not in text
                assert f'"{word}"' not in text
    assert found["released"] == [("admin.py", "release_certified")]
    assert found["rejected"] == [
        ("admin.py", "reject_certified"),
        ("mail.py", "NOT_HELD"),
    ]


def enclosing_function(text: str, offset: int) -> str:
    """Return the name of the def or module constant `offset` falls in."""
    before = text[:offset]
    names: list[tuple[str, str]] = re.findall(
        r"^(?:def (\w+)|([A-Z_]+) = )", before, re.MULTILINE
    )
    function, constant = names[-1]
    return function or constant
