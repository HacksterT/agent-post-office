"""Alerts: the alerter's collapse and command runs, and scripts/telegram-alert.sh.

The alert command is a stub in `tmp_path` that records its argv and stdin.
The script runs against a stub Bot API on 127.0.0.1 and a temporary env file
with made-up values, so no test reads the real `.env` or reaches Telegram.
"""

import ast
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import anyio
import pytest

from postoffice import alerts, db
from tests.helpers import FakeClock, audit_entries
from tests.helpers import send as send_direct

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "telegram-alert.sh"
LINE_KEYS = {
    "event",
    "message_id",
    "sender",
    "recipients",
    "kind",
    "repo",
    "rules",
    "count",
}
TOKEN = "123456789:made-up-zebra-token"
CHAT_ID = "-100424242"
CERTIFIED_LINE = "Open the post office window and enter your PIN to release it."


class Command:
    """A stub alert command that appends `{"argv", "stdin", "token"}` to a log per run.

    `token` records whether `POSTOFFICE_TOKEN` was in its environment, never
    its value. `tail` is Python run after the record, such as a sleep or an
    exit code.
    """

    def __init__(self, directory: Path, tail: str = "") -> None:
        self.log = directory / "alert-runs.jsonl"
        self.path = directory / "alert-command"
        self.path.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys, time\n"
            f"with open({str(self.log)!r}, 'a') as log:\n"
            "    log.write(json.dumps({'argv': sys.argv, 'stdin': sys.stdin.read(),"
            " 'token': 'POSTOFFICE_TOKEN' in os.environ}) + '\\n')\n" + tail
        )
        self.path.chmod(0o755)

    def runs(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def lines(self) -> list[dict[str, Any]]:
        """Return each run's stdin parsed, checking it is one JSON line."""
        parsed = []
        for run in self.runs():
            assert run["argv"] == [str(self.path)]
            assert run["stdin"].endswith("\n")
            assert run["stdin"].count("\n") == 1
            parsed.append(json.loads(run["stdin"]))
        return parsed


@pytest.fixture
def command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Command]:
    """Return a maker of stub commands, each set as $POSTOFFICE_ALERT_COMMAND."""

    def make(tail: str = "") -> Command:
        stub = Command(tmp_path, tail)
        monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
        return stub

    return make


def alert(n: int, event: str = "flagged") -> alerts.Alert:
    recipients = ["claude_code", "claude_desktop@repo-a"]
    return alerts.Alert(event, f"m-{n}", "troy", recipients, "task", "repo-a", ["R1"])


def raise_one(conn: sqlite3.Connection, item: alerts.Alert) -> None:
    with conn:
        alerts.record_alert(conn, item)
    alerts.hand_in(item)


def rows(action: str) -> list[Any]:
    return [row for row in audit_entries() if row[1] == action]


def test_alert_rejects_an_unknown_event():
    with pytest.raises(ValueError):
        alert(1, "delivered")
    for event in alerts.EVENTS:
        assert alert(1, event).event == event


def test_relay_down_is_an_event():
    assert "relay_down" in alerts.EVENTS
    item = alerts.Alert("relay_down", None, None, ["grok"], None, None, [])
    assert item.recipients == ["grok"]


def test_letter_event_reads_only_headers(conn):
    sent = send_direct(
        conn,
        "troy",
        to=["claude_desktop", "claude_code@repo-a"],
        kind="task",
        summary="zebra-summary",
        parts=[{"text": "zebra-body"}],
    )
    item = alerts.letter_event(conn, "flagged", sent["message_id"], ["R2", "R1"])
    assert item == alerts.Alert(
        "flagged",
        sent["message_id"],
        "troy",
        ["claude_code@repo-a", "claude_desktop"],
        "task",
        "repo-a",
        ["R2", "R1"],
    )
    assert "zebra" not in repr(item)
    with pytest.raises(ValueError):
        alerts.letter_event(conn, "flagged", "no-such-message", [])


def test_raise_alert_writes_the_row_in_the_callers_transaction(conn):
    conn.execute("BEGIN")
    alerts.raise_alert(conn, alert(1))
    conn.rollback()
    assert rows("postmaster_alert") == []
    raise_one(conn, alert(1))
    raise_one(conn, alerts.Alert("certified", "m-2", None, [], None, None, []))
    raise_one(conn, alerts.Alert("pin_lockout", None, None, [], None, None, []))
    assert rows("postmaster_alert") == [
        (None, "postmaster_alert", "m-1", "rules=R1"),
        (None, "postmaster_alert", "m-2", "event=certified rules="),
        (None, "postmaster_alert", None, "event=pin_lockout rules="),
    ]


def test_record_alert_writes_the_row_and_hands_nothing_in(
    conn, command, postoffice_home
):
    command()
    alerter = alerts.Alerter(postoffice_home, FakeClock())
    with alerter.registered():
        conn.execute("BEGIN")
        alerts.record_alert(conn, alert(1))
        conn.rollback()
        assert rows("postmaster_alert") == []
        with conn:
            alerts.record_alert(conn, alert(1))
            alerts.record_alert(
                conn, alerts.Alert("certified", "m-2", None, [], None, None, [])
            )
            alerts.record_alert(
                conn, alerts.Alert("pin_lockout", None, None, [], None, None, [])
            )
    assert rows("postmaster_alert") == [
        (None, "postmaster_alert", "m-1", "rules=R1"),
        (None, "postmaster_alert", "m-2", "event=certified rules="),
        (None, "postmaster_alert", None, "event=pin_lockout rules="),
    ]
    assert alerter.due == []
    assert alerter.window_end is None


def test_hand_in_fills_due_only_with_the_command_set(
    conn, command, postoffice_home, monkeypatch
):
    clock = FakeClock()
    alerter = alerts.Alerter(postoffice_home, clock)
    with alerter.registered():
        monkeypatch.delenv(alerts.COMMAND_VAR, raising=False)
        alerts.hand_in(alert(1))
        monkeypatch.setenv(alerts.COMMAND_VAR, "")
        alerts.hand_in(alert(1))
        assert alerter.due == []
        assert alerter.window_end is None
        command()
        alerts.hand_in(alert(2))
    assert alerter.due == [(alert(2), 1)]
    assert alerter.window_end == clock.now + alerts.WINDOW_SECONDS
    assert audit_entries() == []


def test_five_alerts_in_a_minute_give_two_runs(conn, command, postoffice_home):
    stub = command()
    clock = FakeClock()
    start = clock.now
    alerter = alerts.Alerter(postoffice_home, clock)
    with alerter.registered():
        for n, at in enumerate((0, 15, 30, 45, 60), start=1):
            clock.now = start + at
            raise_one(conn, alert(n))
            alerter.dispatch()
        assert [(line["message_id"], line["count"]) for line in stub.lines()] == [
            ("m-1", 1)
        ]
        clock.now = start + alerts.WINDOW_SECONDS + 1
        alerter.dispatch()
        clock.now += alerts.WINDOW_SECONDS
        alerter.dispatch()
    first, summary = stub.lines()
    assert set(first) == set(summary) == LINE_KEYS
    assert first == {
        "event": "flagged",
        "message_id": "m-1",
        "sender": "troy",
        "recipients": ["claude_code", "claude_desktop@repo-a"],
        "kind": "task",
        "repo": "repo-a",
        "rules": ["R1"],
        "count": 1,
    }
    assert summary == {**first, "message_id": "m-5", "count": 4}
    assert len(rows("postmaster_alert")) == 5
    assert rows("postmaster_alert_failed") == []
    assert alerts.WINDOW_SECONDS == 300


def test_a_window_with_nothing_held_closes(conn, command, postoffice_home):
    stub = command()
    clock = FakeClock()
    alerter = alerts.Alerter(postoffice_home, clock)
    with alerter.registered():
        raise_one(conn, alert(1))
        alerter.dispatch()
        clock.now += alerts.WINDOW_SECONDS
        alerter.dispatch()
        raise_one(conn, alert(2))
        alerter.dispatch()
    assert [(line["message_id"], line["count"]) for line in stub.lines()] == [
        ("m-1", 1),
        ("m-2", 1),
    ]


@pytest.mark.parametrize("value", [None, ""])
def test_without_a_command_only_the_row_is_written(
    conn, command, monkeypatch, postoffice_home, value
):
    stub = command()
    if value is None:
        monkeypatch.delenv(alerts.COMMAND_VAR)
    else:
        monkeypatch.setenv(alerts.COMMAND_VAR, value)
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        raise_one(conn, alert(1))
        alerter.dispatch()
    assert rows("postmaster_alert") == [(None, "postmaster_alert", "m-1", "rules=R1")]
    assert stub.runs() == []
    assert rows("postmaster_alert_failed") == []


def test_the_command_is_read_again_when_it_runs(
    conn, command, monkeypatch, postoffice_home
):
    stub = command()
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        raise_one(conn, alert(1))
        monkeypatch.setenv(alerts.COMMAND_VAR, "")
        alerter.dispatch()
    assert stub.runs() == []
    assert rows("postmaster_alert_failed") == []


def test_with_no_running_alerter_nothing_is_kept(conn, command, postoffice_home):
    stub = command()
    raise_one(conn, alert(1))
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        alerter.dispatch()
    assert stub.runs() == []
    assert len(rows("postmaster_alert")) == 1


def test_a_hanging_command_is_cut_off(conn, command, monkeypatch, postoffice_home):
    assert alerts.COMMAND_TIMEOUT_SECONDS == 10
    monkeypatch.setattr(alerts, "COMMAND_TIMEOUT_SECONDS", 0.5)
    stub = command("time.sleep(30)\n")
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        raise_one(conn, alert(1))
        started = time.monotonic()
        alerter.dispatch()
        assert time.monotonic() - started < 10
    assert len(stub.runs()) == 1
    assert rows("postmaster_alert_failed") == [
        (None, "postmaster_alert_failed", "m-1", "timed out")
    ]


def test_a_failing_command_is_recorded_without_its_output(
    conn, command, capfd, postoffice_home
):
    command(
        "sys.stdout.write('zebra-output'); sys.stderr.write('zebra-output')\n"
        "sys.exit(3)\n"
    )
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        raise_one(conn, alert(1))
        alerter.dispatch()
    assert rows("postmaster_alert_failed") == [
        (None, "postmaster_alert_failed", "m-1", "exit=3")
    ]
    assert all("zebra-output" not in str(row) for row in audit_entries())
    captured = capfd.readouterr()
    assert captured.out == captured.err == ""


@pytest.mark.parametrize(
    ("name", "detail"),
    [("alert-command", "not an absolute path"), ("missing", "could not start")],
)
def test_a_command_that_cannot_run(
    conn, command, monkeypatch, tmp_path, postoffice_home, name, detail
):
    stub = command()
    monkeypatch.chdir(tmp_path)
    value = name if detail == "not an absolute path" else str(tmp_path / name)
    monkeypatch.setenv(alerts.COMMAND_VAR, value)
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        raise_one(conn, alert(1))
        alerter.dispatch()
    assert stub.runs() == []
    assert rows("postmaster_alert_failed") == [
        (None, "postmaster_alert_failed", "m-1", detail)
    ]


def test_a_failed_row_that_cannot_be_written_is_swallowed(
    conn, command, monkeypatch, postoffice_home
):
    command("sys.exit(1)\n")
    alerter = alerts.Alerter(postoffice_home)
    with alerter.registered():
        raise_one(conn, alert(1))

        def broken(home: Path | None = None) -> sqlite3.Connection:
            raise sqlite3.OperationalError("disk I/O error")

        with monkeypatch.context() as patch:
            patch.setattr(db, "connect", broken)
            alerter.dispatch()
    assert rows("postmaster_alert_failed") == []


def test_run_registers_while_running(postoffice_home):
    alerter = alerts.Alerter(postoffice_home)

    async def main() -> None:
        async with anyio.create_task_group() as group:
            group.start_soon(alerter.run)
            await anyio.sleep(0.1)
            assert alerts._running[-1] is alerter
            group.cancel_scope.cancel()

    anyio.run(main)
    assert alerter not in alerts._running


# --- scripts/telegram-alert.sh ---


class BotApi:
    """A stub Bot API that records each request's method, path and body."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, bytes]] = []
        self.status = 200
        self.body = b'{"ok": true, "result": {"message_id": 1}}'
        self.base = ""


@pytest.fixture
def bot_api() -> Iterator[BotApi]:
    api = BotApi()

    class Handler(BaseHTTPRequestHandler):
        def record(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            api.requests.append((self.command, self.path, self.rfile.read(length)))
            self.send_response(api.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(api.body)))
            self.end_headers()
            self.wfile.write(api.body)

        do_GET = do_POST = record

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    api.base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield api
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def env_file(tmp_path: Path) -> Path:
    path = tmp_path / "alert.env"
    path.write_text(
        "# made-up values\n"
        "POSTOFFICE_TOKEN_TROY=not-for-the-script\n"
        f'TELEGRAM_BOT_TOKEN="{TOKEN}"\n'
        "SURPRISE=$(touch sourced)\n"
        f"TELEGRAM_CHAT_ID='{CHAT_ID}'\n"
        "TELEGRAM_BOT_TOKEN=second-token-is-ignored\n"
    )
    path.chmod(0o600)
    return path


def header(**fields: Any) -> dict[str, Any]:
    return {
        "event": "flagged",
        "message_id": "20261205T000000Z-abc",
        "sender": "claude_code",
        "recipients": ["claude_desktop@repo-a", "troy"],
        "kind": "task",
        "repo": "repo-a",
        "rules": ["R1", "R3"],
        "count": 1,
        **fields,
    }


RELAY_DOWN = {
    "event": "relay_down",
    "message_id": None,
    "sender": None,
    "recipients": ["grok"],
    "kind": None,
    "repo": None,
    "rules": [],
}


def run_script(
    api: BotApi,
    env: Path,
    line: str,
    path: str | None = None,
    base: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the script against `api`, or against `base` when given.

    `base=""` leaves TELEGRAM_API_BASE unset, so the script uses its default.
    """
    environ = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
    environ["POSTOFFICE_ALERT_ENV_FILE"] = str(env)
    environ.pop("TELEGRAM_API_BASE", None)
    if base is None:
        environ["TELEGRAM_API_BASE"] = api.base
    elif base:
        environ["TELEGRAM_API_BASE"] = base
    if path is not None:
        environ["PATH"] = path
    return subprocess.run(
        ["bash", str(SCRIPT)],
        input=line,
        capture_output=True,
        text=True,
        env=environ,
        cwd=env.parent,
        timeout=30,
        check=False,
    )


def sent_text(api: BotApi) -> str:
    [(method, path, body)] = api.requests
    assert method == "POST"
    assert path == f"/bot{TOKEN}/sendMessage"
    message = json.loads(body)
    assert set(message) == {"chat_id", "text"}
    assert message["chat_id"] == CHAT_ID
    text: str = message["text"]
    return text


def assert_quiet(result: subprocess.CompletedProcess[str]) -> None:
    assert result.stdout == ""
    for secret in (TOKEN, CHAT_ID, "zebra-response"):
        assert secret not in result.stderr


def test_the_script_sends_one_flagged_message(bot_api, env_file):
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert_quiet(result)
    assert sent_text(bot_api) == (
        "Post office: flagged 20261205T000000Z-abc from claude_code to"
        " claude_desktop@repo-a,troy kind task repo repo-a rules R1,R3"
    )
    assert not (env_file.parent / "sourced").exists()


@pytest.mark.parametrize(
    ("fields", "text"),
    [
        (
            {"event": "certified"},
            "Post office: Certified 20261205T000000Z-abc from claude_code to"
            " claude_desktop@repo-a,troy kind task repo repo-a rules R1,R3\n"
            + CERTIFIED_LINE,
        ),
        (
            {
                "event": "pin_lockout",
                "message_id": None,
                "sender": None,
                "recipients": [],
                "kind": None,
                "repo": None,
                "rules": [],
            },
            (
                "Post office: PIN locked none from none to none kind none repo none"
                " rules none"
            ),
        ),
        (
            {"count": 4},
            (
                "Post office: flagged 20261205T000000Z-abc from claude_code to"
                " claude_desktop@repo-a,troy kind task repo repo-a rules R1,R3\n"
                "4 alerts since the last message; this is the latest."
            ),
        ),
        (
            {"repo": None, "rules": []},
            (
                "Post office: flagged 20261205T000000Z-abc from claude_code to"
                " claude_desktop@repo-a,troy kind task repo none rules none"
            ),
        ),
        (
            {
                "event": "wake_dropped",
                "recipients": ["grok"],
                "kind": "note",
                "repo": None,
                "rules": [],
            },
            (
                "Post office: wake dropped 20261205T000000Z-abc from claude_code to"
                " grok kind note repo none rules none"
            ),
        ),
        (
            {
                "event": "wake_dropped",
                "recipients": ["grok"],
                "kind": "note",
                "repo": None,
                "rules": [],
                "count": 3,
            },
            (
                "Post office: wake dropped 20261205T000000Z-abc from claude_code to"
                " grok kind note repo none rules none\n"
                "3 alerts since the last message; this is the latest."
            ),
        ),
        (
            RELAY_DOWN,
            (
                "Post office: relay down for grok. Its agent is not being woken;"
                " see the relay's log."
            ),
        ),
        (
            {**RELAY_DOWN, "count": 3},
            (
                "Post office: relay down for grok. Its agent is not being woken;"
                " see the relay's log.\n"
                "3 alerts since the last message; this is the latest."
            ),
        ),
    ],
)
def test_the_script_variants(bot_api, env_file, fields, text):
    result = run_script(bot_api, env_file, json.dumps(header(**fields)) + "\n")
    assert result.returncode == 0, result.stderr
    assert_quiet(result)
    assert sent_text(bot_api) == text


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (200, b'{"ok": false, "description": "zebra-response"}'),
        (500, b'{"ok": true, "description": "zebra-response"}'),
    ],
)
def test_the_script_fails_when_the_api_refuses(bot_api, env_file, status, body):
    bot_api.status = status
    bot_api.body = body
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n")
    assert result.returncode == 1
    assert len(bot_api.requests) == 1
    assert_quiet(result)
    assert len(result.stderr.splitlines()) == 1


@pytest.mark.parametrize(
    ("env_text", "line"),
    [
        (f"TELEGRAM_CHAT_ID={CHAT_ID}\n", json.dumps(header())),
        (f"TELEGRAM_BOT_TOKEN={TOKEN}\n", json.dumps(header())),
        (f'TELEGRAM_BOT_TOKEN=""\nTELEGRAM_CHAT_ID={CHAT_ID}\n', json.dumps(header())),
        (None, json.dumps(header())),
        (f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT_ID}\n", "{not json"),
        (
            f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT_ID}\n",
            json.dumps(header(event="delivered")),
        ),
        (f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT_ID}\n", ""),
    ],
    ids=[
        "no-token",
        "no-chat-id",
        "empty-token",
        "no-env-file",
        "invalid-json",
        "unknown-event",
        "no-line",
    ],
)
def test_the_script_refuses_without_a_request(bot_api, tmp_path, env_text, line):
    env = tmp_path / "alert.env"
    if env_text is not None:
        env.write_text(env_text)
    result = run_script(bot_api, env, line + "\n")
    assert result.returncode == 1
    assert bot_api.requests == []
    assert_quiet(result)
    assert len(result.stderr.splitlines()) == 1


def test_no_secret_reaches_an_argument_list(bot_api, env_file, tmp_path):
    """Wrap every tool the script runs to record its argv, then run the real one."""
    wrappers = tmp_path / "bin"
    wrappers.mkdir()
    argv_log = tmp_path / "argv.log"
    for tool in ("curl", "jq", "grep", "head", "sed"):
        real = shutil.which(tool)
        assert real is not None
        wrapper = wrappers / tool
        wrapper.write_text(
            f'#!/bin/sh\nprintf "%s\\n" "--- {tool}" "$@" >> "{argv_log}"\n'
            f'exec "{real}" "$@"\n'
        )
        wrapper.chmod(0o755)
    path = f"{wrappers}{os.pathsep}{os.environ['PATH']}"
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n", path)
    assert result.returncode == 0, result.stderr
    assert_quiet(result)
    sent_text(bot_api)
    logged = argv_log.read_text()
    assert logged.splitlines().count("--- curl") == 1
    assert "--config" in logged
    assert TOKEN not in logged
    assert CHAT_ID not in logged


BASE_REFUSAL = (
    "telegram-alert: refusing TELEGRAM_API_BASE: it must be https://,"
    " or http:// to 127.0.0.1, ::1 or localhost"
)


def stub_curl(directory: Path) -> tuple[str, Path]:
    """Put a `curl` first on PATH that logs its argv and fails without a request."""
    wrappers = directory / "bin"
    wrappers.mkdir()
    log = directory / "curl.log"
    curl = wrappers / "curl"
    curl.write_text(f'#!/bin/sh\nprintf "%s\\n" "--- curl" "$@" >> "{log}"\nexit 7\n')
    curl.chmod(0o755)
    return f"{wrappers}{os.pathsep}{os.environ['PATH']}", log


@pytest.mark.parametrize(
    "base",
    [
        "http://example.com",
        "http://127.0.0.1@example.com",
        "http://localhost.example.com",
        "http://127.0.0.1.example.com",
        "api.telegram.org",
        "ftp://127.0.0.1",
        "HTTP://127.0.0.1",
        "http://user@127.0.0.1",
        "http://127.0.0.1:",
        "http://127.0.0.1:80@example.com",
        "http://127.0.0.1/x\nurl = http://example.com/",
        "https://bot-api.invalid/x\nurl = http://example.com/",
        "http://127.0.0.1\nurl = http://example.com/",
        "https://bot-api.invalid/x\rurl = http://example.com/",
        "http://127.0.0.1/x\rurl = http://example.com/",
        "https://bot-api.invalid/x\ty",
        "http://127.0.0.1/x\ty",
        "https://bot-api.invalid/x y",
        "http://localhost/x y",
        "https://bot-api.invalid/x\vy",
        "https://bot-api.invalid/x\fy",
        "https://bot-api.invalid/x\x01y",
        "http://127.0.0.1/x\x01y",
        "https://bot-api.invalid/x\x1fy",
        "http://[::1]/x\x7fy",
    ],
)
def test_the_script_refuses_a_base_off_https_or_loopback(
    bot_api, env_file, tmp_path, base
):
    path, curl_log = stub_curl(tmp_path)
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n", path, base)
    assert result.returncode == 1
    assert result.stderr.splitlines() == [BASE_REFUSAL]
    assert base not in result.stderr
    assert_quiet(result)
    assert not curl_log.exists()
    assert bot_api.requests == []


def test_the_script_sends_through_a_localhost_base(bot_api, env_file):
    base = bot_api.base.replace("127.0.0.1", "localhost")
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n", base=base)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert_quiet(result)
    assert sent_text(bot_api).startswith("Post office: flagged 20261205T000000Z-abc")


@pytest.mark.parametrize(
    "base",
    ["http://[::1]:{port}", "https://bot-api.invalid", ""],
    ids=["ipv6-loopback", "https", "default"],
)
def test_the_script_takes_an_allowed_base_to_curl(bot_api, env_file, tmp_path, base):
    path, curl_log = stub_curl(tmp_path)
    port = bot_api.base.rsplit(":", 1)[1]
    line = json.dumps(header()) + "\n"
    result = run_script(bot_api, env_file, line, path, base.format(port=port))
    assert result.returncode == 1
    assert result.stderr.splitlines() == ["telegram-alert: the Telegram request failed"]
    assert_quiet(result)
    logged = curl_log.read_text()
    assert logged.splitlines().count("--- curl") == 1
    assert TOKEN not in logged
    assert CHAT_ID not in logged
    assert bot_api.requests == []


def test_the_script_runs_curl_with_q_first(bot_api, env_file, tmp_path):
    path, curl_log = stub_curl(tmp_path)
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n", path)
    assert result.returncode == 1
    assert_quiet(result)
    assert curl_log.read_text().splitlines()[:2] == ["--- curl", "-q"]


def test_the_script_ignores_a_curlrc(bot_api, env_file, user_home, monkeypatch):
    """A .curlrc url line would make curl send a second request if it were read."""
    monkeypatch.setenv("CURL_HOME", str(user_home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(user_home))
    (user_home / ".curlrc").write_text(f'url = "{bot_api.base}/from-curlrc"\n')
    result = run_script(bot_api, env_file, json.dumps(header()) + "\n")
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert_quiet(result)
    sent_text(bot_api)


def test_the_script_is_executable():
    staged = subprocess.run(
        ["git", "ls-files", "-s", "scripts/telegram-alert.sh"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=True,
    ).stdout
    assert staged.startswith("100755 ")


# --- No Python module opens a file named .env ---


def env_file_names(source: str) -> list[str]:
    """Return the string constants in `source` that name a `.env` file."""
    return [
        node.value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and (
            node.value == ".env"
            or (
                node.value.endswith("/.env")
                and not any(char.isspace() for char in node.value)
            )
        )
    ]


def test_no_python_module_names_a_dot_env_file():
    sources = sorted((ROOT / "src").rglob("*.py"))
    assert sources
    for source in sources:
        assert env_file_names(source.read_text()) == [], source


def test_the_dot_env_scan_catches_what_it_guards():
    assert env_file_names('open(".env")') == [".env"]
    assert env_file_names('Path(x) / ".env"') == [".env"]
    assert env_file_names('open("/repo/.env")') == ["/repo/.env"]
    assert env_file_names('"""Never read from a `.env` file."""') == []
    assert env_file_names('".env.example"') == []
