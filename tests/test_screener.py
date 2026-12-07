"""The server's postmaster worker: queueing on send, screening after delivery.

Each test runs `server.create_app` with uvicorn in a thread and the stub
model from `test_postmaster`, with the rules file in the temporary home.
"""

import json
import os
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import anyio
import httpx
import pytest
from starlette.testclient import TestClient

from postoffice import alerts, cli, db, mail, postmaster, screener, server, window
from tests import test_postmaster
from tests.helpers import audit_entries, call, free_port, issue, mcp_session, serve
from tests.helpers import send as send_direct
from tests.test_alerts import LINE_KEYS, Command
from tests.test_events import EVENT_KEYS, send_as, subscribe
from tests.test_postmaster import CONFIGURED_MODEL, verdict

KEY = "test-launch-key"
PORT = 7312
REASON = "It asks for a password zebra-reason-5c2e."
SCREENING_VARS = ("POSTOFFICE_POSTMASTER_URL", "POSTOFFICE_POSTMASTER_MODEL")

# The stub model and the rules file, as fixtures here too.
model = test_postmaster.model
rules = test_postmaster.rules


def screening(message_id: str) -> Any:
    """Return the letter's (status, rules, reason), or None without a row."""
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT status, rules, reason FROM screenings WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    finally:
        conn.close()


async def wait_screened(message_id: str) -> Any:
    """Return the letter's screening once it is no longer queued."""
    with anyio.fail_after(10):
        while True:
            row = screening(message_id)
            if row is not None and row[0] != "queued":
                return row
            await anyio.sleep(0.02)


def entries(action: str, message_id: str | None = None) -> list[Any]:
    return [
        row
        for row in audit_entries()
        if row[1] == action and (message_id is None or row[2] == message_id)
    ]


def queue_letter(**kwargs: Any) -> str:
    """Store a letter directly with a `queued` screenings row; return its id."""
    conn = db.connect()
    try:
        message_id = send_direct(conn, "troy", **kwargs)["message_id"]
        with conn:
            conn.execute(
                "INSERT INTO screenings (message_id, status) VALUES (?, 'queued')",
                (message_id,),
            )
        return message_id
    finally:
        conn.close()


@contextmanager
def window_client(home: Path) -> Iterator[TestClient]:
    app = window.build_window_app(home, KEY, PORT)
    with TestClient(
        app, base_url=f"http://127.0.0.1:{PORT}", follow_redirects=False
    ) as client:
        admitted = client.get("/", params={"key": KEY})
        client.cookies.set("po_window", admitted.cookies["po_window"])
        yield client


@pytest.mark.anyio
async def test_send_and_push_do_not_wait_for_the_model(url, model, rules):
    model.answer(verdict("flag", ["R1"], REASON))
    model.gate = threading.Event()
    try:
        async with subscribe(url, issue("claude_code")) as stream:
            message_id = await send_as(
                url, "troy", {"to": "claude_code", "summary": "slow model"}
            )
            event = await stream.event()
        assert event["message_id"] == message_id
        with anyio.fail_after(5):
            while not model.requests:
                await anyio.sleep(0.02)
        assert screening(message_id) == ("queued", None, None)
    finally:
        model.gate.set()
    assert await wait_screened(message_id) == ("flagged", '["R1"]', REASON)


@pytest.mark.anyio
async def test_a_flagged_letter_gets_one_alert_and_window_marks(
    model, rules, postoffice_home
):
    model.answer(verdict("flag", ["R1"], REASON))
    with serve(server.create_app(postoffice_home)) as base:
        message_id = await send_as(
            base, "troy", {"to": ["claude_code", "claude_desktop"], "summary": "pw?"}
        )
        assert (await wait_screened(message_id))[0] == "flagged"
    assert entries("postmaster_alert") == [
        (None, "postmaster_alert", message_id, "rules=R1")
    ]
    assert all("zebra-reason" not in str(row) for row in audit_entries())
    with window_client(postoffice_home) as client:
        rows = [
            row
            for row in client.get("/api/mail").json()
            if row["message_id"] == message_id
        ]
        assert [row["recipient_box"] for row in rows] == [
            "claude_code",
            "claude_desktop",
        ]
        for row in rows:
            assert row["screening"] == {
                "status": "flagged",
                "rules": ["R1"],
                "review": None,
            }
        letter = client.get(f"/api/messages/{message_id}").json()
        assert letter["screening"] == {
            "status": "flagged",
            "rules": ["R1"],
            "review": None,
            "reason": REASON,
        }
    # A restart screens only queued rows: the next one, never the flagged one.
    later = queue_letter(to="claude_code", summary="later")
    with serve(server.create_app(postoffice_home)):
        await wait_screened(later)
    assert len(entries("postmaster_alert", message_id)) == 1
    assert len(entries("postmaster_screen", message_id)) == 1


@pytest.mark.anyio
async def test_a_flagged_letter_runs_the_alert_command_once(
    model, rules, monkeypatch, postoffice_home
):
    model.answer(verdict("flag", ["R1"], REASON))
    stub = Command(postoffice_home)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    with serve(server.create_app(postoffice_home)) as base:
        async with mcp_session(base, issue("troy")) as (session, _):
            sent = await call(
                session,
                "send",
                {
                    "to": ["claude_desktop", "claude_code"],
                    "summary": "zebra-summary pw?",
                    "parts": [{"text": "zebra-body"}],
                },
            )
        message_id = sent["message_id"]
        with anyio.fail_after(10):
            while not stub.runs():
                await anyio.sleep(0.05)
        # Long enough for another dispatch, which must run nothing.
        await anyio.sleep(1.5)
    [run] = stub.runs()
    assert "zebra" not in run["stdin"]
    [line] = stub.lines()
    assert set(line) == LINE_KEYS
    assert line == {
        "event": "flagged",
        "message_id": message_id,
        "sender": "troy",
        "recipients": ["claude_code", "claude_desktop"],
        "kind": "note",
        "repo": None,
        "rules": ["R1"],
        "count": 1,
    }
    assert entries("postmaster_alert") == [
        (None, "postmaster_alert", message_id, "rules=R1")
    ]
    assert entries("postmaster_alert_failed") == []


@pytest.mark.anyio
async def test_a_hanging_alert_command_never_delays_mail(
    model, rules, monkeypatch, postoffice_home
):
    model.answer(verdict("flag", ["R1"], REASON))
    monkeypatch.setattr(alerts, "COMMAND_TIMEOUT_SECONDS", 5)
    stub = Command(postoffice_home, "time.sleep(30)\n")
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    with serve(server.create_app(postoffice_home)) as base:
        first = await send_as(base, "troy", {"to": "claude_desktop", "summary": "a"})
        with anyio.fail_after(10):
            while not stub.runs():
                await anyio.sleep(0.05)
        # The command is hanging now: mail goes on without it.
        async with subscribe(base, issue("claude_code")) as stream:
            second = await send_as(base, "troy", {"to": "claude_code", "summary": "b"})
            assert (await stream.event())["message_id"] == second
        assert (await wait_screened(second))[0] == "flagged"
        assert entries("postmaster_alert_failed") == []
        with anyio.fail_after(10):
            while not entries("postmaster_alert_failed"):
                await anyio.sleep(0.05)
    assert [line["message_id"] for line in stub.lines()] == [first]
    assert entries("postmaster_alert_failed") == [
        (None, "postmaster_alert_failed", first, "timed out")
    ]
    assert len(entries("postmaster_alert")) == 2


@pytest.mark.anyio
async def test_a_model_that_is_down_leaves_the_letter_delivered_and_unscreened(
    url, rules, monkeypatch, postoffice_home
):
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_URL", f"http://127.0.0.1:{free_port()}")
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_MODEL", CONFIGURED_MODEL)
    async with subscribe(url, issue("claude_code")) as stream:
        message_id = await send_as(url, "troy", {"to": "claude_code", "summary": "hi"})
        assert (await stream.event())["message_id"] == message_id
    assert await wait_screened(message_id) == (
        "unscreened",
        "[]",
        postmaster.NOT_REACHABLE,
    )
    async with mcp_session(url, issue("claude_code")) as (session, _):
        listed = await call(session, "check_box")
    assert [item["message_id"] for item in listed["messages"]] == [message_id]
    assert entries("postmaster_alert") == []
    with window_client(postoffice_home) as client:
        [row] = [
            row
            for row in client.get("/api/mail").json()
            if row["message_id"] == message_id
        ]
    assert row["screening"] == {"status": "unscreened", "rules": [], "review": None}
    # Another send wakes the worker; the unscreened letter is not screened again.
    second = await send_as(url, "troy", {"to": "claude_code", "summary": "again"})
    await wait_screened(second)
    assert screening(message_id)[0] == "unscreened"
    assert len(entries("postmaster_screen", message_id)) == 1


@pytest.mark.anyio
async def test_a_new_server_screens_what_was_left_queued(model, rules, postoffice_home):
    model.answer(verdict("clear", [], "Fine."))
    message_id = queue_letter(to="claude_code", summary="left over")
    with serve(server.create_app(postoffice_home)):
        assert await wait_screened(message_id) == ("clear", "[]", "Fine.")
    assert len(model.requests) == 1
    assert entries("postmaster_alert") == []


@pytest.mark.anyio
@pytest.mark.parametrize("unset", SCREENING_VARS)
async def test_with_the_postmaster_off_nothing_is_queued(
    model, rules, monkeypatch, postoffice_home, unset
):
    monkeypatch.delenv(unset)
    waiting = queue_letter(to="claude_desktop", summary="waiting")
    with serve(server.create_app(postoffice_home)) as base:
        async with subscribe(base, issue("claude_code")) as stream:
            async with mcp_session(base, issue("troy")) as (session, _):
                sent = await call(
                    session,
                    "send",
                    {"to": "claude_code", "summary": "off", "parts": [{"text": "hi"}]},
                )
            event = await stream.event()
        message_id = sent["message_id"]
        assert set(sent) == {"message_id", "thread_id", "recipients"}
        assert sent["recipients"] == ["claude_code"]
        assert event["message_id"] == message_id
        await anyio.sleep(0.3)
        assert screening(message_id) is None
        assert screening(waiting) == ("queued", None, None)
    assert [row[:3] for row in entries("send", message_id)] == [
        ("troy", "send", message_id)
    ]
    assert model.requests == []
    assert entries("postmaster_screen") == []


async def agent_views(url: str, message_id: str) -> dict[str, Any]:
    """Return what claude_code sees of one letter: header, envelope and thread."""
    async with mcp_session(url, issue("claude_code")) as (session, _):
        listed = await call(session, "check_box", {"include_read": True})
        [header] = [m for m in listed["messages"] if m["message_id"] == message_id]
        envelope = await call(session, "read", {"message_id": message_id})
        thread = await call(session, "get_thread", {"thread_id": header["thread_id"]})
    return {"header": header, "envelope": envelope, "thread": thread["messages"]}


@pytest.mark.anyio
async def test_agents_see_nothing_of_the_screening(url, model, rules, monkeypatch):
    model.answer(verdict("flag", ["R1"], REASON))
    saved = {name: os.environ[name] for name in SCREENING_VARS}
    for name in SCREENING_VARS:
        monkeypatch.delenv(name)
    async with subscribe(url, issue("claude_code")) as stream:
        plain = await send_as(url, "troy", {"to": "claude_code", "summary": "off"})
        plain_event = await stream.event()
        for name, value in saved.items():
            monkeypatch.setenv(name, value)
        flagged = await send_as(url, "troy", {"to": "claude_code", "summary": "on"})
        flagged_event = await stream.event()
    assert screening(plain) is None
    assert (await wait_screened(flagged))[0] == "flagged"
    before = await agent_views(url, plain)
    after = await agent_views(url, flagged)
    assert set(plain_event) == set(flagged_event) == EVENT_KEYS
    assert (
        set(before["header"])
        == set(after["header"])
        == set(mail.Header.__annotations__)
    )
    assert set(before["envelope"]) == set(after["envelope"])
    assert set(after["envelope"]) == set(mail.Envelope.__annotations__)
    assert [set(item) for item in before["thread"]] == [
        set(item) for item in after["thread"]
    ]
    dumped = json.dumps([after, flagged_event])
    for text in ("screening", "flagged", "zebra-reason", '"rules"', '"R1"'):
        assert text not in dumped


SETTLED_DETAIL = "status=unscreened rules= latency_ms=0 rules_sha256=none"


def full_screening(message_id: str) -> Any:
    """Return every screenings column of the letter's row."""
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT * FROM screenings WHERE message_id = ?", (message_id,)
        ).fetchone()
    finally:
        conn.close()


def fail_screening(
    monkeypatch: pytest.MonkeyPatch, bad: str, error: Exception
) -> list[str]:
    """Make `postmaster.screen` raise `error` for `bad`; return the ids called."""
    original = postmaster.screen
    calls: list[str] = []

    def screen(
        conn: Any, message_id: str, home: Path | None = None, **kwargs: Any
    ) -> Any:
        calls.append(message_id)
        if message_id == bad:
            raise error
        return original(conn, message_id, home, **kwargs)

    monkeypatch.setattr(postmaster, "screen", screen)
    return calls


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error", [RuntimeError("boom"), postmaster.Refused(postmaster.SETTLED)]
)
async def test_one_bad_letter_does_not_stop_the_worker(
    model, rules, monkeypatch, postoffice_home, error
):
    bad = queue_letter(to="claude_code", summary="bad")
    good = queue_letter(to="claude_code", summary="good")
    calls = fail_screening(monkeypatch, bad, error)
    with serve(server.create_app(postoffice_home)) as base:
        assert (await wait_screened(good))[0] == "clear"
        assert await wait_screened(bad) == (
            "unscreened",
            "[]",
            screener.SCREEN_FAILED,
        )
        async with httpx.AsyncClient() as client:
            health = await client.get(f"{base}/healthz")
        assert health.json() == {"ok": True}
        # A later send wakes the worker, which never selects the settled letter.
        later = await send_as(base, "troy", {"to": "claude_code", "summary": "later"})
        await wait_screened(later)
    assert calls == [bad, good, later]
    row = full_screening(bad)
    assert row[:6] == (bad, "unscreened", "[]", "screening failed", None, None)
    assert row[6] is not None
    assert entries("postmaster_screen", bad) == [
        (None, "postmaster_screen", bad, SETTLED_DETAIL)
    ]
    assert entries("postmaster_alert", bad) == []
    assert all("boom" not in str(item) for item in audit_entries())
    assert "boom" not in str(row)


@pytest.mark.anyio
async def test_a_settled_letter_is_not_screened_after_a_restart(
    model, rules, monkeypatch, postoffice_home
):
    bad = queue_letter(to="claude_code", summary="bad")
    calls = fail_screening(monkeypatch, bad, RuntimeError("boom"))
    with serve(server.create_app(postoffice_home)):
        assert (await wait_screened(bad))[0] == "unscreened"
    assert calls == [bad]
    later = queue_letter(to="claude_code", summary="after the restart")
    with serve(server.create_app(postoffice_home)):
        assert (await wait_screened(later))[0] == "clear"
    assert calls == [bad, later]
    assert screening(bad) == ("unscreened", "[]", screener.SCREEN_FAILED)
    assert len(entries("postmaster_screen", bad)) == 1


@pytest.mark.anyio
async def test_a_row_settled_elsewhere_is_left_alone(
    model, rules, monkeypatch, postoffice_home
):
    bad = queue_letter(to="claude_code", summary="certified meanwhile")
    good = queue_letter(to="claude_code", summary="good")
    original = postmaster.screen

    def screen(
        conn: Any, message_id: str, home: Path | None = None, **kwargs: Any
    ) -> Any:
        if message_id == bad:
            other = db.connect()
            try:
                with other:
                    other.execute(
                        "UPDATE screenings SET status = 'certified'"
                        " WHERE message_id = ?",
                        (message_id,),
                    )
            finally:
                other.close()
            raise postmaster.Refused(postmaster.SETTLED)
        return original(conn, message_id, home, **kwargs)

    monkeypatch.setattr(postmaster, "screen", screen)
    with serve(server.create_app(postoffice_home)):
        assert (await wait_screened(good))[0] == "clear"
    assert screening(bad) == ("certified", None, None)
    assert entries("postmaster_screen", bad) == []
    assert entries("postmaster_alert", bad) == []


@pytest.mark.anyio
async def test_a_failed_settle_falls_back_to_skipping(
    model, rules, monkeypatch, postoffice_home
):
    bad = queue_letter(to="claude_code", summary="bad")
    good = queue_letter(to="claude_code", summary="good")
    calls = fail_screening(monkeypatch, bad, RuntimeError("boom"))
    settles: list[str] = []

    def settle_failed(conn: Any, message_id: str) -> None:
        settles.append(message_id)
        raise RuntimeError("settle failed")

    monkeypatch.setattr(screener, "settle_failed", settle_failed)
    with serve(server.create_app(postoffice_home)) as base:
        assert (await wait_screened(good))[0] == "clear"
        later = await send_as(base, "troy", {"to": "claude_code", "summary": "later"})
        await wait_screened(later)
    assert calls == [bad, good, later]
    assert settles == [bad]
    assert screening(bad) == ("queued", None, None)
    assert entries("postmaster_screen", bad) == []


class FailingCommit:
    """A connection whose first `with` exit without an error rolls back and
    raises `sqlite3.OperationalError`, as a failed commit would; later ones
    commit normally."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.failed = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self.conn, name)

    def __enter__(self) -> Self:
        self.conn.__enter__()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        if exc_type is None and not self.failed:
            self.failed = True
            self.conn.rollback()
            raise sqlite3.OperationalError("commit failed")
        return self.conn.__exit__(exc_type, exc, tb)


def test_a_verdict_whose_commit_fails_hands_no_alert_in(
    model, rules, monkeypatch, postoffice_home
):
    model.answer(verdict("flag", ["R1"], REASON))
    message_id = queue_letter(to="claude_code", summary="pw?")
    stub = Command(postoffice_home)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    original = db.connect

    def connect(*args: Any, **kwargs: Any) -> Any:
        return FailingCommit(original(*args, **kwargs))

    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        monkeypatch.setattr(db, "connect", connect)
        assert screener.Screener(postoffice_home).screen_next() is True
        monkeypatch.setattr(db, "connect", original)
        assert len(model.requests) == 1
        assert alerter.due == []
        assert alerter.held is None
        assert alerter.held_count == 0
        assert alerter.window_end is None
        alerter.dispatch()
    assert stub.runs() == []
    assert screening(message_id) == ("unscreened", "[]", screener.SCREEN_FAILED)
    assert entries("postmaster_screen", message_id) == [
        (None, "postmaster_screen", message_id, SETTLED_DETAIL)
    ]
    assert entries("postmaster_alert", message_id) == []


def test_a_failed_hand_in_leaves_the_verdict_committed(
    model, rules, monkeypatch, postoffice_home
):
    model.answer(verdict("flag", ["R1"], REASON))
    message_id = queue_letter(to="claude_code", summary="pw?")
    handed: list[alerts.Alert] = []

    def hand_in(alert: alerts.Alert) -> None:
        handed.append(alert)
        raise RuntimeError("hand-in failed")

    monkeypatch.setattr(alerts, "hand_in", hand_in)
    worker = screener.Screener(postoffice_home)
    assert worker.screen_next() is True
    assert [alert.message_id for alert in handed] == [message_id]
    assert screening(message_id) == ("flagged", '["R1"]', REASON)
    assert entries("postmaster_alert", message_id) == [
        (None, "postmaster_alert", message_id, "rules=R1")
    ]
    assert len(entries("postmaster_screen", message_id)) == 1
    assert message_id not in worker.skipped
    assert worker.screen_next() is False


def test_queue_writes_only_while_the_postmaster_is_on(conn, monkeypatch):
    message_id = send_direct(conn, "troy", to="claude_code")["message_id"]
    with conn:
        assert postmaster.queue(conn, message_id) is False
    assert screening(message_id) is None
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_MODEL", "gemma-cloud")
    with conn:
        assert postmaster.queue(conn, message_id) is False
    assert screening(message_id) is None
    monkeypatch.setenv("POSTOFFICE_POSTMASTER_MODEL", CONFIGURED_MODEL)
    with conn:
        assert postmaster.queue(conn, message_id) is True
    assert screening(message_id) == ("queued", None, None)
    with conn:
        conn.execute(
            "UPDATE screenings SET status = 'flagged' WHERE message_id = ?",
            (message_id,),
        )
        assert postmaster.queue(conn, message_id) is True
    assert screening(message_id)[0] == "flagged"


def wait_requests(model: test_postmaster.Model, count: int) -> None:
    """Wait until the stub model holds `count` requests."""
    deadline = time.monotonic() + 10
    while len(model.requests) < count:
        assert time.monotonic() < deadline
        time.sleep(0.02)


def start_worker(worker: screener.Screener, results: list[bool]) -> threading.Thread:
    """Run one `screen_next` of `worker` in a thread, appending its result."""
    thread = threading.Thread(target=lambda: results.append(worker.screen_next()))
    thread.start()
    return thread


def spy_alerts(monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """Record the message id of every alert handed in; return the list."""
    original = alerts.hand_in
    raised: list[str | None] = []

    def hand_in(alert: alerts.Alert) -> None:
        raised.append(alert.message_id)
        original(alert)

    monkeypatch.setattr(alerts, "hand_in", hand_in)
    return raised


def test_two_worker_screenings_of_one_letter_write_one_verdict(
    model, rules, monkeypatch, postoffice_home
):
    raised = spy_alerts(monkeypatch)
    model.answer(verdict("flag", ["R1"], REASON))
    model.gate = threading.Event()
    message_id = queue_letter(to="claude_code", summary="raced")
    workers = [screener.Screener(postoffice_home) for _ in range(2)]
    results: list[bool] = []
    threads: list[threading.Thread] = []
    try:
        threads = [start_worker(worker, results) for worker in workers]
        wait_requests(model, 2)
    finally:
        model.gate.set()
        for thread in threads:
            thread.join(10)
    assert results == [True, True]
    assert screening(message_id) == ("flagged", '["R1"]', REASON)
    assert len(entries("postmaster_screen", message_id)) == 1
    assert entries("postmaster_alert", message_id) == [
        (None, "postmaster_alert", message_id, "rules=R1")
    ]
    assert raised == [message_id]
    assert all(worker.skipped == set() for worker in workers)


def test_a_worker_finishing_after_the_check_writes_nothing(
    model, rules, monkeypatch, postoffice_home, capsys
):
    raised = spy_alerts(monkeypatch)
    model.answer(verdict("flag", ["R1"], REASON))
    model.gate = threading.Event()
    message_id = queue_letter(to="claude_code", summary="checked meanwhile")
    worker = screener.Screener(postoffice_home)
    results: list[bool] = []
    thread: threading.Thread | None = None
    try:
        thread = start_worker(worker, results)
        wait_requests(model, 1)
        # The worker is held in its model call; the check settles the letter
        # with an answer that does not wait for the gate.
        monkeypatch.setattr(
            postmaster, "_ask", lambda *_: ("clear", [], "Checked.", CONFIGURED_MODEL)
        )
        assert cli.main(["postmaster", "check", message_id]) == 0
        capsys.readouterr()
    finally:
        model.gate.set()
        if thread is not None:
            thread.join(10)
    assert results == [True]
    assert screening(message_id) == ("clear", "[]", "Checked.")
    assert [row[3].split()[0] for row in entries("postmaster_screen", message_id)] == [
        "status=clear"
    ]
    assert entries("postmaster_alert", message_id) == []
    assert raised == []
    assert worker.skipped == set()


def test_the_check_still_replaces_a_worker_verdict(
    model, rules, postoffice_home, capsys
):
    model.answer(verdict("flag", ["R1"], REASON))
    message_id = queue_letter(to="claude_code", summary="flagged first")
    assert screener.Screener(postoffice_home).screen_next() is True
    assert screening(message_id) == ("flagged", '["R1"]', REASON)
    model.answer(verdict("clear", [], "Fine."))
    assert cli.main(["postmaster", "check", message_id]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "clear"
    assert screening(message_id) == ("clear", "[]", "Fine.")
    assert len(entries("postmaster_screen", message_id)) == 2
    assert len(entries("postmaster_alert", message_id)) == 1


@pytest.mark.anyio
async def test_shutdown_does_not_wait_for_the_model(model, rules, postoffice_home):
    model.answer(verdict("clear", [], "Fine."))
    model.gate = threading.Event()
    message_id = queue_letter(to="claude_code", summary="held at shutdown")
    try:
        with serve(server.create_app(postoffice_home)):
            with anyio.fail_after(10):
                while not model.requests:
                    await anyio.sleep(0.02)
            leaving = time.monotonic()
        assert time.monotonic() - leaving < 5
        assert not model.gate.is_set()
        assert screening(message_id) == ("queued", None, None)
    finally:
        model.gate.set()
    # The abandoned thread finishes its call and writes over the queued row.
    assert await wait_screened(message_id) == ("clear", "[]", "Fine.")
