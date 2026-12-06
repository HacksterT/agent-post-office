"""`postoffice relay`: start-up refusals, the collapse window, the webhook POST and push.

A fake webhook (a Starlette app on a free port) records every request's
path, headers and body; its `/events` route is a stub stream that records
connections. Refusals run `cli.main` in-process; the end-to-end case runs
the command as a subprocess against an in-process server. Short delays come
from patched constants, never real 60-second waits. Every test checks that
the webhook url, the key, the secret file path, the token and the server URL
never reach stdout or stderr.
"""

import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from postoffice import alerts, auth, cli, db, events, relay, server, shim
from tests.helpers import (
    POSTOFFICE,
    FakeClock,
    add_repo,
    audit_entries,
    call,
    git_init,
    issue,
    mcp_session,
    send,
    serve,
)
from tests.test_alerts import Command

KEY = "made-up-webhook-key-0123456789"
TOKEN = "made-up-relay-token-0123456789"
NO_KEYCHAIN_SECURITY = '#!/bin/sh\necho called >> "$SECURITY_LOG"\nexit 44\n'
PAYLOAD_KEYS = {
    "event",
    "box",
    "message_id",
    "thread_id",
    "message_ids",
    "sender_box",
    "kind",
    "repo_id",
    "response_expected",
    "at",
    "count",
}
AT = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
TROY_TOKEN = (
    "postoffice relay: refusing a troy token: the relay never relays troy's mail"
)
NO_BOX = (
    "postoffice relay: refusing the stream: the server did not name the token's box"
)
UNUSABLE = f"postoffice relay: {relay.UNUSABLE}"
BAD_SHAPE = f"postoffice relay: {relay.BAD_SHAPE}"
BAD_URL = f"postoffice relay: {relay.BAD_URL}"


@dataclass
class Hit:
    path: str
    headers: dict[str, str]
    body: bytes


@dataclass
class FakeWebhook:
    """Records each request; `/hook` answers `status`, `/cookie` sets a cookie.

    `/events` streams `events`, naming `box` in `X-Postoffice-Box` when set.
    """

    status: int = 200
    hits: list[Hit] = field(default_factory=list)
    events: list[bytes] = field(default_factory=list)
    box: str | None = None
    base: str = ""

    def paths(self, path: str) -> list[Hit]:
        return [hit for hit in self.hits if hit.path == path]

    def app(self) -> Starlette:
        async def record(request: Request) -> Hit:
            hit = Hit(request.url.path, dict(request.headers), await request.body())
            self.hits.append(hit)
            return hit

        async def hook(request: Request) -> Response:
            await record(request)
            return JSONResponse({"ok": True}, status_code=self.status)

        async def redirect(request: Request) -> Response:
            await record(request)
            return Response(status_code=302, headers={"Location": "/target"})

        async def target(request: Request) -> Response:
            await record(request)
            return JSONResponse({"ok": True})

        async def cookie(request: Request) -> Response:
            await record(request)
            response = JSONResponse({"ok": True})
            response.set_cookie("session", "made-up-session")
            return response

        async def stream(request: Request) -> Response:
            await record(request)

            async def body() -> AsyncIterator[bytes]:
                for chunk in self.events:
                    yield chunk
                await anyio.sleep_forever()

            headers = {} if self.box is None else {"X-Postoffice-Box": self.box}
            return StreamingResponse(
                body(), media_type="text/event-stream", headers=headers
            )

        return Starlette(
            routes=[
                Route("/hook", hook, methods=["POST"]),
                Route("/redirect", redirect, methods=["POST"]),
                Route("/target", target, methods=["POST", "GET"]),
                Route("/cookie", cookie, methods=["POST"]),
                Route("/events", stream),
            ]
        )


@pytest.fixture(autouse=True)
def logging_restored() -> Iterator[None]:
    """`relay.main` disables logging process-wide; turn it back on after each test."""
    yield
    logging.disable(logging.NOTSET)


@pytest.fixture(autouse=True)
def security_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a `security` first on PATH that records each call and finds no item."""
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    script = fake_bin / "security"
    script.write_text(NO_KEYCHAIN_SECURITY)
    script.chmod(0o755)
    log = tmp_path / "security.log"
    monkeypatch.setenv("SECURITY_LOG", str(log))
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
    for name in (
        "POSTOFFICE_TOKEN",
        "POSTOFFICE_BOX",
        "POSTOFFICE_URL",
        alerts.COMMAND_VAR,
    ):
        monkeypatch.delenv(name, raising=False)
    return log


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    fake = FakeWebhook()
    with serve(fake.app()) as base:
        fake.base = base
        yield fake


def write_secret(path: Path, content: str | bytes, mode: int = 0o600) -> Path:
    data = content.encode() if isinstance(content, str) else content
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.chmod(path, mode)
    return path


def secret_json(url: str, auth_scheme: str = "bearer", **extra: Any) -> str:
    return json.dumps({"url": url, "key": KEY, "auth": auth_scheme, **extra})


def assert_clean(text: str, *secrets: str) -> None:
    """None of the webhook url, key, path, token or server URL is in `text`."""
    for secret in (KEY, TOKEN, *secrets):
        assert secret not in text


def refused(capsys: pytest.CaptureFixture[str], argv: list[str]) -> str:
    """Run `postoffice relay <argv>`; expect exit 2, empty stdout and one line."""
    code = cli.main(["relay", *argv])
    out = capsys.readouterr()
    assert code == 2
    assert out.out == ""
    assert out.err.endswith("\n")
    assert "Traceback" not in out.err
    [line] = out.err.splitlines()
    return line


def event(n: int, **fields: Any) -> relay.Event:
    return relay.Event(
        fields.get("message_id", f"01JMESSAGE{n:015d}"),
        fields.get("thread_id", f"01JTHREAD{n:016d}"),
        "claude_code",
        "note",
        None,
        None,
    )


class Stderr:
    """Accumulates what the in-process relay writes to stderr."""

    def __init__(self, capsys: pytest.CaptureFixture[str]) -> None:
        self.capsys = capsys
        self.out = ""
        self.err = ""

    def read(self) -> str:
        captured = self.capsys.readouterr()
        self.out += captured.out
        self.err += captured.err
        return self.err

    async def wait_for(self, line: str, seconds: float = 10) -> None:
        with anyio.fail_after(seconds):
            while f"postoffice relay: {line}\n" not in self.read():
                await anyio.sleep(0.02)


async def wait_hits(fake: FakeWebhook, path: str, count: int, seconds: float = 10):
    with anyio.fail_after(seconds):
        while len(fake.paths(path)) < count:
            await anyio.sleep(0.02)
    return fake.paths(path)


# Start-up refusals


@pytest.mark.parametrize(
    "case, expected",
    [
        ("symlink", UNUSABLE),
        ("mode 0640", UNUSABLE),
        ("mode 0604", UNUSABLE),
        ("over 4096 bytes", UNUSABLE),
        ("missing", UNUSABLE),
        ("not UTF-8", UNUSABLE),
        ("a folder", UNUSABLE),
        ("not JSON", BAD_SHAPE),
        ("JSON array", BAD_SHAPE),
        ("missing key", BAD_SHAPE),
        ("extra key", BAD_SHAPE),
        ("empty key", BAD_SHAPE),
        ("key with a space", BAD_SHAPE),
        ("auth basic", BAD_SHAPE),
        ("url not a string", BAD_SHAPE),
        ("http to a non-loopback host", BAD_URL),
        ("ftp url", BAD_URL),
        ("url with userinfo", BAD_URL),
        ("https with no host", BAD_URL),
        ("url with a space", BAD_URL),
        ("url with a control character", BAD_URL),
        ("url with a bad port", BAD_URL),
    ],
)
def test_bad_secret_file_exits_2_without_connecting(
    case, expected, tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_TOKEN", TOKEN)
    monkeypatch.setenv("POSTOFFICE_URL", f"{webhook.base}/mcp")
    hook = f"{webhook.base}/hook"
    path = tmp_path / "relay-secret.json"
    valid = secret_json(hook)
    if case == "symlink":
        path.symlink_to(write_secret(tmp_path / "real-secret.json", valid))
    elif case == "mode 0640":
        write_secret(path, valid, 0o640)
    elif case == "mode 0604":
        write_secret(path, valid, 0o604)
    elif case == "over 4096 bytes":
        write_secret(path, secret_json(hook, padding="x" * 4096))
    elif case == "missing":
        pass
    elif case == "not UTF-8":
        write_secret(path, b'{"url": "\xff"}')
    elif case == "a folder":
        path.mkdir(mode=0o700)
    else:
        content = {
            "not JSON": "url = nope",
            "JSON array": json.dumps([hook, KEY, "bearer"]),
            "missing key": json.dumps({"url": hook, "auth": "bearer"}),
            "extra key": secret_json(hook, note="x"),
            "empty key": json.dumps({"url": hook, "key": "", "auth": "bearer"}),
            "key with a space": json.dumps(
                {"url": hook, "key": "made up", "auth": "bearer"}
            ),
            "auth basic": secret_json(hook, "basic"),
            "url not a string": json.dumps({"url": 7, "key": KEY, "auth": "bearer"}),
            "http to a non-loopback host": secret_json("http://192.0.2.10/hook"),
            "ftp url": secret_json("ftp://127.0.0.1/hook"),
            "url with userinfo": secret_json(
                hook.replace("http://", "http://user:pw@")
            ),
            "https with no host": secret_json("https:///hook"),
            "url with a space": secret_json(f"{hook} x"),
            "url with a control character": secret_json(f"{hook}\x07"),
            "url with a bad port": secret_json("https://127.0.0.1:99999/hook"),
        }[case]
        write_secret(path, content)
    line = refused(capsys, ["--secret-file", str(path)])
    assert line == expected
    assert_clean(line, str(path), hook, webhook.base)
    assert webhook.hits == []


def test_troy_is_refused_before_any_token_or_file(
    tmp_path, webhook, capsys, monkeypatch, security_log
):
    monkeypatch.setenv("POSTOFFICE_BOX", "troy")
    monkeypatch.setenv("POSTOFFICE_URL", f"{webhook.base}/mcp")
    path = write_secret(tmp_path / "s.json", secret_json(f"{webhook.base}/hook"))
    line = refused(capsys, ["--secret-file", str(path)])
    assert line == (
        "postoffice relay: refusing the troy box: the relay never relays troy's mail"
    )
    assert not security_log.exists()
    assert webhook.hits == []
    assert_clean(line, str(path), webhook.base)


def test_server_off_this_machine_is_refused_before_the_token(
    tmp_path, webhook, capsys, monkeypatch, security_log
):
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_URL", "http://192.0.2.1:7311/mcp")
    path = write_secret(tmp_path / "s.json", secret_json(f"{webhook.base}/hook"))
    line = refused(capsys, ["--secret-file", str(path)])
    assert line == (
        "postoffice relay: refusing to send the token to a server off this machine"
    )
    assert not security_log.exists()
    assert webhook.hits == []
    assert_clean(line, str(path), webhook.base, "192.0.2.1")


def test_other_server_is_refused_before_the_token(
    tmp_path, webhook, capsys, monkeypatch, security_log
):
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_URL", f"{webhook.base}/mcp")
    path = write_secret(tmp_path / "s.json", secret_json(f"{webhook.base}/hook"))
    other = "http://127.0.0.1:1/mcp"
    line = refused(capsys, ["--server", other, "--secret-file", str(path)])
    assert (
        line
        == "postoffice relay: refusing --server: it is not the configured server URL"
    )
    assert not security_log.exists()
    assert webhook.hits == []
    assert_clean(line, str(path), webhook.base, other)


def test_server_naming_the_configured_url_passes(
    tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_TOKEN", TOKEN)
    monkeypatch.setenv("POSTOFFICE_URL", f"{webhook.base}/mcp")
    path = write_secret(tmp_path / "s.json", secret_json(f"{webhook.base}/hook"))
    named = webhook.base.replace("http://", "http://user:pw@") + "/mcp"
    events_url, headers, hook = relay.start(named, str(path))
    assert events_url == f"{webhook.base}/events"
    assert headers == {"Authorization": f"Bearer {TOKEN}"}
    assert hook == relay.Webhook(f"{webhook.base}/hook", KEY, "bearer")
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")
    assert webhook.hits == []


def test_no_token_exits_2_naming_the_box(
    tmp_path, webhook, capsys, monkeypatch, security_log
):
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_URL", f"{webhook.base}/mcp")
    path = write_secret(tmp_path / "s.json", secret_json(f"{webhook.base}/hook"))
    line = refused(capsys, ["--secret-file", str(path)])
    assert line == (
        "postoffice relay: no token (set POSTOFFICE_TOKEN, or run:"
        " postoffice admin issue-token grok --keychain)"
    )
    assert security_log.read_text() == "called\n"
    assert webhook.hits == []
    assert_clean(line, str(path), webhook.base)


# The collapse window


def test_collapse_window_holds_and_sends_the_latest(capsys):
    assert relay.WINDOW_SECONDS == 60
    assert relay.MESSAGE_IDS_MAX == 50
    clock = FakeClock()
    collapser = relay.Collapser(clock)
    first, second, third = event(1), event(2), event(3)
    collapser.hand_in(first)
    assert collapser.take_due() == [relay.Post(first, [first.message_id], 1)]
    clock.now += 10
    collapser.hand_in(second)
    collapser.hand_in(first)
    clock.now += 10
    collapser.hand_in(third)
    collapser.hand_in(second)
    clock.now += 39.9
    assert collapser.take_due() == []
    clock.now += 0.1
    [post] = collapser.take_due()
    assert post == relay.Post(third, [second.message_id, third.message_id], 2)
    body = relay.payload("grok", post)
    assert body["message_id"] == third.message_id
    assert body["thread_id"] == third.thread_id
    assert body["message_ids"] == [second.message_id, third.message_id]
    assert body["count"] == 2
    # The window the summary opened ends with nothing held, so it closes.
    clock.now += 60
    assert collapser.take_due() == []
    assert collapser.window_end is None
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


def test_collapse_lists_at_most_50_ids(capsys):
    clock = FakeClock()
    collapser = relay.Collapser(clock)
    collapser.hand_in(event(0))
    collapser.take_due()
    held = [event(n) for n in range(1, 53)]
    for item in held:
        collapser.hand_in(item)
    clock.now += 60
    [post] = collapser.take_due()
    assert post.count == 52
    assert post.message_ids == [item.message_id for item in held[:50]]
    assert post.event == held[-1]
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


def test_parse_event_skips_malformed_and_keeps_only_typed_fields():
    assert relay.parse_event("not json") is None
    assert relay.parse_event("[1]") is None
    assert relay.parse_event('{"message_id": "m", "sender_box": "s"}') is None
    parsed = relay.parse_event(
        json.dumps(
            {
                "message_id": "m",
                "sender_box": "s",
                "kind": "task",
                "thread_id": 5,
                "repo_id": "repo-a",
                "response_expected": "yes",
                "summary": "ignored",
            }
        )
    )
    assert parsed == relay.Event("m", None, "s", "task", "repo-a", None)


# The webhook POST


@pytest.mark.anyio
async def test_bearer_headers(webhook, capsys):
    hook = relay.Webhook(f"{webhook.base}/hook", KEY, "bearer")
    await relay.deliver(hook, "grok", relay.Post(event(1), ["01JX"], 1))
    [hit] = webhook.paths("/hook")
    assert hit.headers["authorization"] == f"Bearer {KEY}"
    assert hit.headers["content-type"] == "application/json"
    assert "x-webhook-signature-v2" not in hit.headers
    assert set(json.loads(hit.body)) == PAYLOAD_KEYS
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


@pytest.mark.anyio
async def test_hmac_v2_headers_verify(webhook, capsys):
    hook = relay.Webhook(f"{webhook.base}/hook", KEY, "hmac-v2")
    await relay.deliver(hook, "hermes", relay.Post(event(1), ["01JX"], 1))
    [hit] = webhook.paths("/hook")
    timestamp = hit.headers["x-webhook-timestamp"]
    assert abs(int(timestamp) - time.time()) < 10
    expected = hmac.new(
        KEY.encode(), f"{timestamp}.".encode() + hit.body, hashlib.sha256
    ).hexdigest()
    assert hit.headers["x-webhook-signature-v2"] == expected
    assert hit.headers["content-type"] == "application/json"
    assert "authorization" not in hit.headers
    assert json.loads(hit.body)["box"] == "hermes"
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


@pytest.mark.anyio
async def test_redirect_is_not_followed(webhook, capsys, monkeypatch):
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.01, 0.01))
    url = f"{webhook.base}/redirect"
    await relay.deliver(
        relay.Webhook(url, KEY, "bearer"), "grok", relay.Post(event(1), ["m"], 1)
    )
    assert len(webhook.paths("/redirect")) == 3
    assert webhook.paths("/target") == []
    out = capsys.readouterr()
    assert out.out == ""
    assert out.err.splitlines() == [
        "postoffice relay: webhook failed (HTTP 302)",
        "postoffice relay: webhook failed (HTTP 302)",
        "postoffice relay: webhook failed (HTTP 302)",
        "postoffice relay: webhook event dropped",
    ]
    assert_clean(out.err, url)


@pytest.mark.anyio
async def test_cookie_is_never_sent_back(webhook, capsys):
    hook = relay.Webhook(f"{webhook.base}/cookie", KEY, "bearer")
    await relay.deliver(hook, "grok", relay.Post(event(1), ["a"], 1))
    await relay.deliver(hook, "grok", relay.Post(event(2), ["b"], 1))
    hits = webhook.paths("/cookie")
    assert len(hits) == 2
    assert all("cookie" not in hit.headers for hit in hits)
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


@pytest.mark.anyio
async def test_no_answer_is_a_failed_attempt(capsys, monkeypatch):
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.01, 0.01))
    url = "http://127.0.0.1:1/hook"
    await relay.deliver(
        relay.Webhook(url, KEY, "bearer"), "grok", relay.Post(event(1), ["m"], 1)
    )
    out = capsys.readouterr()
    assert out.err.splitlines() == [
        "postoffice relay: webhook failed (no answer)",
        "postoffice relay: webhook failed (no answer)",
        "postoffice relay: webhook failed (no answer)",
        "postoffice relay: webhook event dropped",
    ]
    assert_clean(out.err, url)


@pytest.mark.anyio
async def test_held_post_goes_out_at_window_end(tmp_path, webhook, capsys, monkeypatch):
    """Three events on a stub stream: one POST at once, one when the window ends."""
    monkeypatch.setattr(relay, "WINDOW_SECONDS", 0.5)
    monkeypatch.setattr(relay, "TICK_SECONDS", 0.05)
    blocks = []
    for n in (1, 2, 3):
        data = {
            "message_id": f"01JMSG{n}",
            "thread_id": f"01JTHREAD{n}",
            "sender_box": "claude_code",
            "kind": "note",
            "repo_id": None,
            "summary": "SECRET-SUMMARY",
            "response_expected": None,
        }
        blocks.append(f"data: {json.dumps(data)}\n\n".encode())
    blocks.append(blocks[0])
    webhook.events = blocks
    webhook.box = "grok"
    stderr = Stderr(capsys)
    hook = relay.Webhook(f"{webhook.base}/hook", KEY, "bearer")
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(
            relay.Relay(hook, "grok").run,
            f"{webhook.base}/events",
            {"Authorization": f"Bearer {TOKEN}"},
        )
        [first] = await wait_hits(webhook, "/hook", 1)
        assert json.loads(first.body)["count"] == 1
        await anyio.sleep(0.2)
        assert len(webhook.paths("/hook")) == 1
        hits = await wait_hits(webhook, "/hook", 2)
        await anyio.sleep(0.8)
        tasks.cancel_scope.cancel()
    assert len(webhook.paths("/hook")) == 2
    second = json.loads(hits[1].body)
    assert second["count"] == 2
    assert second["message_id"] == "01JMSG3"
    assert second["thread_id"] == "01JTHREAD3"
    assert second["message_ids"] == ["01JMSG2", "01JMSG3"]
    assert all(b"SECRET-SUMMARY" not in hit.body for hit in webhook.hits)
    [events_hit] = webhook.paths("/events")
    assert events_hit.headers["authorization"] == f"Bearer {TOKEN}"
    assert events_hit.headers["accept"] == "text/event-stream"
    assert not any(name.startswith("x-postoffice") for name in events_hit.headers)
    stderr.read()
    assert stderr.out == ""
    assert stderr.err == "postoffice relay: connected\n"


# End to end against the server


def add_grok(capsys: pytest.CaptureFixture[str]) -> str:
    assert cli.main(["admin", "add-box", "grok", "--name", "GrokBot"]) == 0
    capsys.readouterr()
    return issue("grok")


async def send_to_grok(
    url: str, summary: str, body: str, to: str = "grok"
) -> dict[str, Any]:
    async with mcp_session(url, issue("claude_code")) as (session, _):
        return await call(
            session,
            "send",
            {"to": to, "summary": summary, "parts": [{"text": body}]},
        )


@contextmanager
def relay_process(
    argv: list[str], env: dict[str, str], stdout_path: Path, stderr_path: Path
) -> Iterator[subprocess.Popen[bytes]]:
    """Run the relay command with its output in files; stop it on exit."""
    with open(stdout_path, "wb") as stdout, open(stderr_path, "wb") as stderr:
        process = subprocess.Popen(argv, env=env, stdout=stdout, stderr=stderr)
        try:
            yield process
        finally:
            process.terminate()
            process.wait(timeout=10)


@pytest.mark.anyio
async def test_end_to_end_one_send_one_post(url, tmp_path, webhook, capsys):
    grok_token = add_grok(capsys)
    hook = f"{webhook.base}/hook"
    path = write_secret(tmp_path / "relay-secret.json", secret_json(hook))
    env = {
        **os.environ,
        "POSTOFFICE_BOX": "grok",
        "POSTOFFICE_TOKEN": grok_token,
        "POSTOFFICE_URL": f"{url}/mcp",
    }
    stdout_path = tmp_path / "relay-stdout.log"
    stderr_path = tmp_path / "relay-stderr.log"
    argv = [POSTOFFICE, "relay", "--secret-file", str(path)]
    with relay_process(argv, env, stdout_path, stderr_path) as process:
        with anyio.fail_after(20):
            while b"connected" not in stderr_path.read_bytes():
                await anyio.sleep(0.05)
        sent = await send_to_grok(url, "MARKER-SUMMARY-7f3a", "MARKER-BODY-91c2")
        [hit] = await wait_hits(webhook, "/hook", 1, 20)
        await anyio.sleep(1)
        assert process.poll() is None
    assert len(webhook.paths("/hook")) == 1
    payload = json.loads(hit.body)
    assert set(payload) == PAYLOAD_KEYS
    assert payload["event"] == "postoffice_mail"
    assert payload["box"] == "grok"
    assert payload["message_id"] == sent["message_id"]
    assert payload["thread_id"] == sent["thread_id"]
    assert payload["message_ids"] == [sent["message_id"]]
    assert payload["sender_box"] == "claude_code"
    assert payload["kind"] == "note"
    assert payload["count"] == 1
    assert AT.match(payload["at"])
    request_text = hit.body.decode() + json.dumps(hit.headers)
    for marker in ("MARKER-SUMMARY-7f3a", "MARKER-BODY-91c2"):
        assert marker not in request_text
    assert grok_token not in request_text
    assert stdout_path.read_bytes() == b""
    err = stderr_path.read_text()
    assert err == "postoffice relay: connected\n"
    assert_clean(err, grok_token, str(path), hook, url)


@pytest.mark.anyio
async def test_end_to_end_repo_addressed_send_one_post(url, tmp_path, webhook, capsys):
    # Only claude_code gets repo-tagged deliveries: mail to grok@<repo> is
    # delivered untagged, so the relay's one stream pushes it with its repo.
    add_repo("demo", git_init(tmp_path / "demo"))
    grok_token = add_grok(capsys)
    hook = f"{webhook.base}/hook"
    path = write_secret(tmp_path / "relay-secret.json", secret_json(hook))
    env = {
        **os.environ,
        "POSTOFFICE_BOX": "grok",
        "POSTOFFICE_TOKEN": grok_token,
        "POSTOFFICE_URL": f"{url}/mcp",
    }
    stdout_path = tmp_path / "relay-stdout.log"
    stderr_path = tmp_path / "relay-stderr.log"
    argv = [POSTOFFICE, "relay", "--secret-file", str(path)]
    with relay_process(argv, env, stdout_path, stderr_path) as process:
        with anyio.fail_after(20):
            while b"connected" not in stderr_path.read_bytes():
                await anyio.sleep(0.05)
        sent = await send_to_grok(
            url, "MARKER-SUMMARY-5d1e", "MARKER-BODY-c04b", to="grok@demo"
        )
        [hit] = await wait_hits(webhook, "/hook", 1, 20)
        await anyio.sleep(1)
        assert process.poll() is None
    assert sent["recipients"] == ["grok"]
    assert len(webhook.paths("/hook")) == 1
    payload = json.loads(hit.body)
    assert set(payload) == PAYLOAD_KEYS
    assert payload["message_id"] == sent["message_id"]
    assert payload["repo_id"] == "demo"
    assert payload["count"] == 1
    request_text = hit.body.decode() + json.dumps(hit.headers)
    for marker in ("MARKER-SUMMARY-5d1e", "MARKER-BODY-c04b"):
        assert marker not in request_text
    assert grok_token not in request_text
    assert stdout_path.read_bytes() == b""
    err = stderr_path.read_text()
    assert err == "postoffice relay: connected\n"
    assert_clean(err, grok_token, str(path), hook, url)


@pytest.mark.anyio
async def test_failing_webhook_is_retried_twice_then_dropped(
    url, tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.05, 0.1))
    webhook.status = 500
    stub = Command(tmp_path)
    grok_token = add_grok(capsys)
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_TOKEN", grok_token)
    monkeypatch.setenv("POSTOFFICE_URL", f"{url}/mcp")
    hook = f"{webhook.base}/hook"
    path = write_secret(tmp_path / "relay-secret.json", secret_json(hook, "hmac-v2"))
    events_url, headers, target = relay.start(None, str(path))
    stderr = Stderr(capsys)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(relay.Relay(target, "grok").run, events_url, headers)
        await stderr.wait_for("connected")
        sent = await send_to_grok(url, "hello", "body")
        await stderr.wait_for("webhook event dropped")
        await anyio.sleep(0.5)
        tasks.cancel_scope.cancel()
    hits = webhook.paths("/hook")
    assert len(hits) == 3
    assert {json.loads(hit.body)["message_id"] for hit in hits} == {sent["message_id"]}
    assert stderr.err.splitlines() == [
        "postoffice relay: connected",
        "postoffice relay: webhook failed (HTTP 500)",
        "postoffice relay: webhook failed (HTTP 500)",
        "postoffice relay: webhook failed (HTTP 500)",
        "postoffice relay: webhook event dropped",
    ]
    assert stderr.out == ""
    assert_clean(stderr.err, grok_token, str(path), hook, url)
    conn = db.connect()
    try:
        [(acked_at,)] = conn.execute(
            "SELECT acked_at FROM deliveries WHERE message_id = ?",
            (sent["message_id"],),
        ).fetchall()
    finally:
        conn.close()
    assert acked_at is None
    assert stub.runs() == []


# The dropped-wake alert

DROPPED = [
    "postoffice relay: connected",
    "postoffice relay: webhook failed (HTTP 500)",
    "postoffice relay: webhook failed (HTTP 500)",
    "postoffice relay: webhook failed (HTTP 500)",
    "postoffice relay: webhook event dropped",
]


def start_grok(
    url: str,
    tmp_path: Path,
    webhook: FakeWebhook,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, Path, str, dict[str, str], relay.Webhook]:
    """Add the grok box and run the start-up checks with its token in the environment.

    Returns the token, the secret file's path, the events URL, the headers and
    the webhook.
    """
    grok_token = add_grok(capsys)
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    monkeypatch.setenv("POSTOFFICE_TOKEN", grok_token)
    monkeypatch.setenv("POSTOFFICE_URL", f"{url}/mcp")
    hook = f"{webhook.base}/hook"
    path = write_secret(tmp_path / "relay-secret.json", secret_json(hook))
    events_url, headers, target = relay.start(None, str(path))
    return grok_token, path, events_url, headers, target


async def wait_runs(stub: Command, count: int, seconds: float = 10) -> None:
    with anyio.fail_after(seconds):
        while len(stub.runs()) < count:
            await anyio.sleep(0.02)


@pytest.mark.anyio
async def test_dropped_wake_runs_the_alert_command_once(
    url, tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.05, 0.1))
    monkeypatch.setattr(alerts, "WINDOW_SECONDS", 0.5)
    monkeypatch.setattr(alerts, "DISPATCH_INTERVAL_SECONDS", 0.05)
    webhook.status = 500
    stub = Command(tmp_path)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    grok_token, path, events_url, headers, target = start_grok(
        url, tmp_path, webhook, capsys, monkeypatch
    )
    stderr = Stderr(capsys)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(relay.Relay(target, "grok").run, events_url, headers)
        await stderr.wait_for("connected")
        sent = await send_to_grok(url, "hello", "body")
        await stderr.wait_for("webhook event dropped")
        await wait_runs(stub, 1)
        # Past the retry delays and the alert window.
        await anyio.sleep(1.2)
        tasks.cancel_scope.cancel()
    hits = webhook.paths("/hook")
    assert len(hits) == 3
    assert {json.loads(hit.body)["message_id"] for hit in hits} == {sent["message_id"]}
    [line] = stub.lines()
    assert list(line) == [
        "event",
        "message_id",
        "sender",
        "recipients",
        "kind",
        "repo",
        "rules",
        "count",
    ]
    assert line == {
        "event": "wake_dropped",
        "message_id": sent["message_id"],
        "sender": "claude_code",
        "recipients": ["grok"],
        "kind": "note",
        "repo": None,
        "rules": [],
        "count": 1,
    }
    assert [run["token"] for run in stub.runs()] == [False]
    stderr.read()
    assert stderr.err.splitlines() == DROPPED
    assert stderr.out == ""
    hook = f"{webhook.base}/hook"
    assert_clean(stderr.err, grok_token, str(path), hook, url)
    assert_clean(stub.log.read_text(), grok_token, str(path), hook, url)
    assert [row for row in audit_entries() if row[1].startswith("postmaster")] == []


def stub_stream(webhook: FakeWebhook, count: int) -> None:
    """Make the fake `/events` stream `count` letters to grok."""
    blocks = []
    for n in range(1, count + 1):
        data = {
            "message_id": f"01JMSG{n}",
            "thread_id": f"01JTHREAD{n}",
            "sender_box": "claude_code",
            "kind": "task",
            "repo_id": None,
            "summary": "SECRET-SUMMARY",
            "response_expected": True,
        }
        blocks.append(f"data: {json.dumps(data)}\n\n".encode())
    webhook.events = blocks
    webhook.box = "grok"


@pytest.mark.anyio
async def test_a_wake_that_succeeds_raises_no_alert(
    tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setattr(alerts, "DISPATCH_INTERVAL_SECONDS", 0.05)
    stub = Command(tmp_path)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    stub_stream(webhook, 1)
    stderr = Stderr(capsys)
    hook = relay.Webhook(f"{webhook.base}/hook", KEY, "bearer")
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(
            relay.Relay(hook, "grok").run,
            f"{webhook.base}/events",
            {"Authorization": f"Bearer {TOKEN}"},
        )
        await wait_hits(webhook, "/hook", 1)
        await anyio.sleep(0.5)
        tasks.cancel_scope.cancel()
    assert stub.runs() == []
    stderr.read()
    assert stderr.err == "postoffice relay: connected\n"


@pytest.mark.anyio
async def test_drops_in_one_window_collapse_to_one_more_run(
    tmp_path, webhook, capsys, monkeypatch
):
    """Three drops: one run at once, one naming the latest when the window ends."""
    monkeypatch.setattr(relay, "WINDOW_SECONDS", 0)
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.01, 0.01))
    monkeypatch.setattr(alerts, "WINDOW_SECONDS", 1.5)
    monkeypatch.setattr(alerts, "DISPATCH_INTERVAL_SECONDS", 0.05)
    webhook.status = 500
    stub = Command(tmp_path)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    stub_stream(webhook, 3)
    stderr = Stderr(capsys)
    hook = relay.Webhook(f"{webhook.base}/hook", KEY, "bearer")
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(
            relay.Relay(hook, "grok").run,
            f"{webhook.base}/events",
            {"Authorization": f"Bearer {TOKEN}"},
        )
        with anyio.fail_after(10):
            while stderr.read().count("webhook event dropped") < 3:
                await anyio.sleep(0.02)
        await wait_runs(stub, 1)
        await anyio.sleep(0.3)
        assert len(stub.runs()) == 1
        await wait_runs(stub, 2)
        # The next window ends with nothing held: no third run.
        await anyio.sleep(2)
        tasks.cancel_scope.cancel()
    first, summary = stub.lines()
    assert first == {
        "event": "wake_dropped",
        "message_id": "01JMSG1",
        "sender": "claude_code",
        "recipients": ["grok"],
        "kind": "task",
        "repo": None,
        "rules": [],
        "count": 1,
    }
    assert summary == {**first, "message_id": "01JMSG3", "count": 2}
    assert len(webhook.paths("/hook")) == 9
    stderr.read()
    assert stderr.err.splitlines() == ["postoffice relay: connected", *DROPPED[1:] * 3]
    assert "SECRET-SUMMARY" not in stub.log.read_text()


@pytest.mark.parametrize("case", ["exit", "relative"])
@pytest.mark.anyio
async def test_a_failed_alert_prints_one_line_and_relaying_goes_on(
    case, url, tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setattr(relay, "WINDOW_SECONDS", 0)
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.05, 0.1))
    monkeypatch.setattr(alerts, "DISPATCH_INTERVAL_SECONDS", 0.05)
    webhook.status = 500
    stub = Command(tmp_path, "sys.stdout.write('zebra'); sys.exit(3)\n")
    monkeypatch.chdir(tmp_path)
    command = str(stub.path) if case == "exit" else stub.path.name
    monkeypatch.setenv(alerts.COMMAND_VAR, command)
    grok_token, path, events_url, headers, target = start_grok(
        url, tmp_path, webhook, capsys, monkeypatch
    )
    stderr = Stderr(capsys)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(relay.Relay(target, "grok").run, events_url, headers)
        await stderr.wait_for("connected")
        await send_to_grok(url, "first", "body")
        await stderr.wait_for("alert failed")
        webhook.status = 200
        later = await send_to_grok(url, "later", "body")
        [*_, hit] = await wait_hits(webhook, "/hook", 4)
        await anyio.sleep(0.3)
        tasks.cancel_scope.cancel()
    assert json.loads(hit.body)["message_id"] == later["message_id"]
    assert len(stub.runs()) == (1 if case == "exit" else 0)
    stderr.read()
    assert stderr.err.splitlines() == [*DROPPED, "postoffice relay: alert failed"]
    assert "zebra" not in stderr.err
    hook = f"{webhook.base}/hook"
    assert_clean(stderr.err, grok_token, str(path), hook, url)
    assert [row for row in audit_entries() if row[1].startswith("postmaster")] == []


@pytest.mark.parametrize("case", ["exit", "relative", "missing", "timeout"])
def test_the_relay_alerter_never_opens_a_store(case, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(alerts, "COMMAND_TIMEOUT_SECONDS", 0.3)
    tail = "time.sleep(30)\n" if case == "timeout" else "sys.exit(3)\n"
    stub = Command(tmp_path, tail)
    monkeypatch.chdir(tmp_path)
    command = {
        "exit": str(stub.path),
        "relative": stub.path.name,
        "missing": str(tmp_path / "missing"),
        "timeout": str(stub.path),
    }[case]
    monkeypatch.setenv(alerts.COMMAND_VAR, command)
    opened: list[Any] = []
    monkeypatch.setattr(db, "connect", lambda *args, **kwargs: opened.append(args))
    target = relay.Relay(
        relay.Webhook("https://example.invalid/hook", KEY, "bearer"), "grok"
    )
    target.wake_dropped(relay.Post(event(1), ["m"], 1))
    target.alerter.dispatch()
    assert opened == []
    assert target.alerter.home is None
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "postoffice relay: alert failed\n")


def test_without_a_command_a_drop_hands_in_nothing(tmp_path, capsys):
    target = relay.Relay(
        relay.Webhook("https://example.invalid/hook", KEY, "bearer"), "grok"
    )
    target.wake_dropped(relay.Post(event(1), ["m"], 1))
    assert target.alerter.due == []
    assert target.alerter.window_end is None
    target.alerter.dispatch()
    out = capsys.readouterr()
    assert (out.out, out.err) == ("", "")


@pytest.mark.anyio
async def test_a_slow_alert_command_never_delays_the_next_wake(
    url, tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setattr(relay, "WINDOW_SECONDS", 0)
    monkeypatch.setattr(relay, "RETRY_DELAYS_SECONDS", (0.05, 0.1))
    monkeypatch.setattr(alerts, "DISPATCH_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr(alerts, "COMMAND_TIMEOUT_SECONDS", 4)
    webhook.status = 500
    stub = Command(tmp_path, "time.sleep(30)\n")
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    _, _, events_url, headers, target = start_grok(
        url, tmp_path, webhook, capsys, monkeypatch
    )
    stderr = Stderr(capsys)
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(relay.Relay(target, "grok").run, events_url, headers)
        await stderr.wait_for("connected")
        await send_to_grok(url, "first", "body")
        await stderr.wait_for("webhook event dropped")
        # The command is running and sleeping.
        await wait_runs(stub, 1)
        webhook.status = 200
        started = time.monotonic()
        later = await send_to_grok(url, "later", "body")
        [*_, hit] = await wait_hits(webhook, "/hook", 4)
        assert time.monotonic() - started < 2
        assert "alert failed" not in stderr.read()
        await stderr.wait_for("alert failed")
        tasks.cancel_scope.cancel()
    assert json.loads(hit.body)["message_id"] == later["message_id"]
    stderr.read()
    assert stderr.err.splitlines() == [*DROPPED, "postoffice relay: alert failed"]


def relay_until_exit(
    tmp_path: Path, env: dict[str, str], hook: str
) -> tuple[int, str, str, Path]:
    """Run the relay until it exits on its own, within 20 seconds.

    Returns its exit code, stdout, stderr and the secret file's path.
    """
    path = write_secret(tmp_path / "relay-secret.json", secret_json(hook))
    stdout_path = tmp_path / "relay-stdout.log"
    stderr_path = tmp_path / "relay-stderr.log"
    argv = [POSTOFFICE, "relay", "--secret-file", str(path)]
    with relay_process(argv, env, stdout_path, stderr_path) as process:
        code = process.wait(timeout=20)
    return code, stdout_path.read_text(), stderr_path.read_text(), path


@pytest.mark.parametrize("box", [None, "grok"])
def test_troy_token_is_refused_once_the_stream_names_troy(
    box, url, tmp_path, webhook, capsys
):
    if box is not None:
        add_grok(capsys)
    troy_token = issue("troy")
    conn = db.connect()
    try:
        send(conn, "claude_code", to="troy")
    finally:
        conn.close()
    hook = f"{webhook.base}/hook"
    env = {**os.environ, "POSTOFFICE_TOKEN": troy_token, "POSTOFFICE_URL": f"{url}/mcp"}
    if box is not None:
        env["POSTOFFICE_BOX"] = box
    code, out, err, path = relay_until_exit(tmp_path, env, hook)
    assert code == 2
    assert out == ""
    assert err == f"{TROY_TOKEN}\n"
    assert webhook.paths("/hook") == []
    assert_clean(err, troy_token, str(path), hook, url)


def test_stream_naming_no_box_is_refused(tmp_path, webhook):
    data = {
        "message_id": "01JMSG1",
        "thread_id": "01JTHREAD1",
        "sender_box": "claude_code",
        "kind": "note",
        "repo_id": None,
        "summary": "hello",
        "response_expected": None,
    }
    webhook.events = [f"data: {json.dumps(data)}\n\n".encode()]
    hook = f"{webhook.base}/hook"
    env = {
        **os.environ,
        "POSTOFFICE_BOX": "grok",
        "POSTOFFICE_TOKEN": TOKEN,
        "POSTOFFICE_URL": f"{webhook.base}/mcp",
    }
    code, out, err, path = relay_until_exit(tmp_path, env, hook)
    assert code == 2
    assert out == ""
    assert err == f"{NO_BOX}\n"
    assert len(webhook.paths("/events")) == 1
    assert webhook.paths("/hook") == []
    assert_clean(err, str(path), hook, webhook.base)


@pytest.mark.parametrize(
    "box, refusal",
    [("troy", TROY_TOKEN), ("Grok", NO_BOX), ("", NO_BOX), ("grok", None)],
)
def test_accept_checks_the_named_box(box, refusal):
    target = relay.Relay(
        relay.Webhook("https://example.invalid/hook", KEY, "bearer"), "grok"
    )
    accepted = target.accept(httpx.Headers({"X-Postoffice-Box": box}))
    assert accepted is (refusal is None)
    expected = None if refusal is None else refusal.removeprefix(relay.PREFIX)
    assert target.refusal == expected


def counting(app: ASGIApp, times: list[float]) -> ASGIApp:
    """Wrap `app`, recording the time of each `/events` request."""

    async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == "/events":
            times.append(time.monotonic())
        await app(scope, receive, send)

    return wrapped


@pytest.mark.anyio
async def test_revoke_ends_the_stream_and_reconnects_with_backoff(
    postoffice_home, tmp_path, webhook, capsys, monkeypatch
):
    monkeypatch.setattr(events, "HEARTBEAT_SECONDS", 0.1)
    monkeypatch.setattr(shim, "BACKOFF_START_SECONDS", 0.2)
    monkeypatch.setattr(shim, "BACKOFF_MAX_SECONDS", 0.4)
    grok_token = add_grok(capsys)
    times: list[float] = []
    with serve(counting(server.create_app(postoffice_home), times)) as url:
        monkeypatch.setenv("POSTOFFICE_BOX", "grok")
        monkeypatch.setenv("POSTOFFICE_TOKEN", grok_token)
        monkeypatch.setenv("POSTOFFICE_URL", f"{url}/mcp")
        hook = f"{webhook.base}/hook"
        path = write_secret(tmp_path / "relay-secret.json", secret_json(hook))
        events_url, headers, target = relay.start(None, str(path))
        stderr = Stderr(capsys)
        ended = False

        async def run() -> None:
            nonlocal ended
            await relay.Relay(target, "grok").run(events_url, headers)
            ended = True

        async with anyio.create_task_group() as tasks:
            tasks.start_soon(run)
            await stderr.wait_for("connected")
            conn = db.connect()
            try:
                with conn:
                    auth.revoke(conn, auth.hash_token(grok_token)[:8])
            finally:
                conn.close()
            await stderr.wait_for("stream lost")
            before = len(times)
            await anyio.sleep(3)
            after = len(times)
            assert not ended
            tasks.cancel_scope.cancel()
    # Each wait is at least half the current delay: 0.1 s, then 0.2 s or more.
    assert 3 <= after - before <= 20
    stderr.read()
    assert stderr.err == "postoffice relay: connected\npostoffice relay: stream lost\n"
    assert stderr.out == ""
    assert_clean(stderr.err, grok_token, str(path), hook, url)
    assert webhook.hits == []
