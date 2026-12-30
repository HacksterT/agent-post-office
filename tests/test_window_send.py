"""The window's write path: troy's sends through the server's own `send` tool."""

import json
import logging
import sqlite3
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import anyio
import anyio.to_thread
import httpx
import pytest
from starlette.testclient import TestClient

from postoffice import auth, cli, db, token, window
from tests.helpers import audit_entries, execute, free_port, issue, send
from tests.test_events import subscribe
from tests.test_rejections import GITHUB_TOKEN
from tests.test_window import snapshot

PORT = 7312
KEY = "test-launch-key"
BASE = f"http://127.0.0.1:{PORT}"
ADMIT = "Open the link postoffice window printed."
NO_TOKEN = (
    "No token for troy in the Keychain."
    " Run: postoffice admin issue-token troy --keychain"
)
TOKEN_REFUSED = (
    "The post office server refused the troy token."
    " Run: postoffice admin issue-token troy --keychain"
)
INACTIVE = "The troy box is not active."
TO_LIST = "to must be a box id or a list of 1 to 16 different box ids."
REPLY_WANTED = "response_expected must be true or false."
NOTE = {
    "to": "claude_code",
    "repo": "repo-a",
    "kind": "note",
    "summary": "from the window",
    "text": "Hello from troy.",
}


class Keychain:
    """A stubbed `security`: troy's token, or a failure while `token` is None."""

    def __init__(self) -> None:
        self.token: str | None = None
        self.calls: list[list[str]] = []


@pytest.fixture
def keychain(monkeypatch: pytest.MonkeyPatch) -> Keychain:
    stub = Keychain()
    real_run = subprocess.run

    def run(argv: list[str], **kwargs: Any) -> Any:
        if argv[0] != "security":
            return real_run(argv, **kwargs)
        stub.calls.append(argv)
        assert kwargs == {
            "capture_output": True,
            "check": False,
            "timeout": token.KEYCHAIN_TIMEOUT_SECONDS,
        }
        if stub.token is None:
            return subprocess.CompletedProcess(argv, 44, b"", b"")
        return subprocess.CompletedProcess(argv, 0, stub.token.encode() + b"\n", b"")

    monkeypatch.setattr(subprocess, "run", run)
    return stub


@contextmanager
def admitted(home: Path, server_url: str) -> Iterator[TestClient]:
    """A TestClient on the window app, admitted with its launch key."""
    app = window.build_window_app(home, KEY, PORT, server_url=server_url)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        response = client.get("/", params={"key": KEY})
        assert response.status_code == 303
        client.cookies.set("po_window", response.cookies["po_window"])
        yield client


def csrf_of(client: TestClient) -> str:
    response = client.get("/api/session")
    assert response.status_code == 200
    value: str = response.json()["csrf"]
    return value


def guarded(csrf: str) -> dict[str, str]:
    return {
        "X-Window-CSRF": csrf,
        "Origin": BASE,
        "Content-Type": "application/json",
    }


def post_send(client: TestClient, body: dict[str, Any]) -> httpx.Response:
    csrf = csrf_of(client)
    response: httpx.Response = client.post(
        "/api/send", content=json.dumps(body), headers=guarded(csrf)
    )
    return response


def messages() -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT message_id, sender_box, repo_id, kind, summary, parts_json,"
            " in_reply_to, thread_id FROM messages ORDER BY message_id"
        ).fetchall()
    finally:
        conn.close()


def message_count() -> int:
    return len(messages())


def assert_no_leak(
    secret: str,
    response: httpx.Response,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert secret not in response.text
    assert secret not in str(response.headers)
    formatter = logging.Formatter()
    for record in caplog.records:
        assert secret not in formatter.format(record)
    assert secret not in caplog.text
    captured = capsys.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err


@pytest.mark.anyio
async def test_success_is_sent_as_troy_and_pushed(
    url, repos, keychain, postoffice_home, caplog, capsys
):
    caplog.set_level(logging.DEBUG)
    claude_code = issue("claude_code")
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        async with subscribe(url, claude_code, repos["repo-a"]) as stream:
            response = await anyio.to_thread.run_sync(post_send, client, NOTE)
            event = await stream.event()
    assert response.status_code == 200
    message_id = response.json()["message_id"]
    assert response.json() == {"message_id": message_id}
    [stored] = messages()
    assert stored[:6] == (
        message_id,
        "troy",
        "repo-a",
        "note",
        "from the window",
        stored[5],
    )
    assert json.loads(stored[5]) == [{"text": "Hello from troy."}]
    conn = db.connect()
    try:
        delivered = conn.execute(
            "SELECT recipient_box, recipient_repo FROM deliveries WHERE message_id = ?",
            (message_id,),
        ).fetchall()
    finally:
        conn.close()
    assert delivered == [("claude_code", "repo-a")]
    assert ("troy", "send", message_id, None) in audit_entries()
    assert event["message_id"] == message_id
    assert event["sender_box"] == "troy"
    assert keychain.calls[-1] == [
        "security",
        "find-generic-password",
        "-s",
        "postoffice",
        "-a",
        "troy",
        "-w",
    ]
    assert_no_leak(keychain.token, response, caplog, capsys)


def test_send_ignores_proxy_variables(url, repos, keychain, postoffice_home, proxy):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(client, NOTE)
    assert response.status_code == 200
    message_id = response.json()["message_id"]
    assert response.json() == {"message_id": message_id}
    [stored] = messages()
    assert stored[:5] == (message_id, "troy", "repo-a", "note", "from the window")
    assert proxy.accepted == 0


def test_reply_stays_in_the_thread(url, keychain, postoffice_home):
    keychain.token = issue("troy")
    conn = db.connect()
    try:
        original = send(conn, "claude_code", to="troy", summary="question")
    finally:
        conn.close()
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(
            client,
            {
                "to": "claude_code",
                "kind": "note",
                "summary": "Re: question",
                "text": "answer",
                "in_reply_to": original["message_id"],
                "repo": None,
            },
        )
    assert response.status_code == 200
    reply_id = response.json()["message_id"]
    by_id = {row[0]: row for row in messages()}
    assert by_id[reply_id][1] == "troy"
    assert by_id[reply_id][6] == original["message_id"]
    assert by_id[reply_id][7] == by_id[original["message_id"]][7]


REFUSALS = {
    "missing-csrf": {"X-Window-CSRF": None},
    "wrong-csrf": {"X-Window-CSRF": "not-the-csrf-value"},
    "missing-origin": {"Origin": None},
    "evil-origin": {"Origin": "http://evil.example"},
    "other-port-origin": {"Origin": "http://127.0.0.1:7313"},
    "https-origin": {"Origin": f"https://127.0.0.1:{PORT}"},
    "text-plain": {"Content-Type": "text/plain"},
    "form": {"Content-Type": "application/x-www-form-urlencoded"},
    "missing-content-type": {"Content-Type": None},
}


@pytest.mark.parametrize("change", REFUSALS.values(), ids=REFUSALS.keys())
def test_csrf_refusals(url, repos, keychain, postoffice_home, change):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        for name, value in change.items():
            if value is None:
                del headers[name]
            else:
                headers[name] = value
        keychain.calls.clear()
        audit_before = audit_entries()
        response = client.post("/api/send", content=json.dumps(NOTE), headers=headers)
    assert response.status_code == 403
    assert response.text == "Refused."
    assert response.headers["content-type"].startswith("text/plain")
    assert message_count() == 0
    assert audit_entries() == audit_before
    assert keychain.calls == []


def test_send_without_the_cookie_gets_the_gate(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        keychain.calls.clear()
        audit_before = audit_entries()
        client.cookies.clear()
        response = client.post("/api/send", content=json.dumps(NOTE), headers=headers)
    assert response.status_code == 401
    assert response.text == ADMIT
    assert message_count() == 0
    assert audit_entries() == audit_before
    assert keychain.calls == []


def test_json_with_a_charset_passes_the_guard(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        headers["Content-Type"] = "application/json; charset=utf-8"
        response = client.post("/api/send", content=json.dumps(NOTE), headers=headers)
    assert response.status_code == 200
    assert message_count() == 1


@pytest.mark.parametrize("origin_host", ["localhost", "[::1]"])
def test_origin_matches_the_host_used(
    url, repos, keychain, postoffice_home, origin_host
):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        headers["Host"] = f"{origin_host}:{PORT}"
        headers["Origin"] = f"http://{origin_host}:{PORT}"
        response = client.post("/api/send", content=json.dumps(NOTE), headers=headers)
        assert response.status_code == 200
        headers["Origin"] = BASE
        response = client.post("/api/send", content=json.dumps(NOTE), headers=headers)
        assert response.status_code == 403
    assert message_count() == 1


BAD_BODIES = {
    "not-json": (b"{", "The request body must be a JSON object."),
    "not-object": (b'["claude_code"]', "The request body must be a JSON object."),
    "missing-to": (
        json.dumps({k: v for k, v in NOTE.items() if k != "to"}).encode(),
        "to must be a string.",
    ),
    "text-not-string": (
        json.dumps({**NOTE, "text": ["x"]}).encode(),
        "text must be a string.",
    ),
    "repo-not-string": (
        json.dumps({**NOTE, "repo": 1}).encode(),
        "repo must be a string or null.",
    ),
    "in-reply-to-not-string": (
        json.dumps({**NOTE, "in_reply_to": True}).encode(),
        "in_reply_to must be a string or null.",
    ),
    "response-expected-string": (
        json.dumps({**NOTE, "response_expected": "true"}).encode(),
        REPLY_WANTED,
    ),
    "response-expected-number": (
        json.dumps({**NOTE, "response_expected": 1}).encode(),
        REPLY_WANTED,
    ),
    "response-expected-null": (
        json.dumps({**NOTE, "response_expected": None}).encode(),
        REPLY_WANTED,
    ),
    "to-empty-list": (
        json.dumps({**NOTE, "to": []}).encode(),
        TO_LIST,
    ),
    "to-list-non-string": (
        json.dumps({**NOTE, "to": ["claude_code", 7]}).encode(),
        TO_LIST,
    ),
    "to-list-duplicate": (
        json.dumps({**NOTE, "to": ["claude_code", "claude_code"]}).encode(),
        TO_LIST,
    ),
    "to-list-of-17": (
        json.dumps({**NOTE, "to": [f"box_{n}" for n in range(17)]}).encode(),
        TO_LIST,
    ),
}


@pytest.mark.parametrize("case", BAD_BODIES.values(), ids=BAD_BODIES.keys())
def test_bad_bodies(url, repos, keychain, postoffice_home, case):
    body, error = case
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        keychain.calls.clear()
        audit_before = audit_entries()
        response = client.post("/api/send", content=body, headers=headers)
    assert response.status_code == 400
    assert response.json() == {"error": error}
    assert keychain.calls == []
    assert message_count() == 0
    assert audit_entries() == audit_before


TOO_LARGE = {"error": "The request body is over 524288 bytes."}
OVER_CAP = b" " * (window.SEND_BODY_MAX_BYTES + 1)


def chunks_of(body: bytes, size: int = 65536) -> Iterator[bytes]:
    for start in range(0, len(body), size):
        yield body[start : start + size]


OVERSIZED = {
    "content-length": ({}, OVER_CAP),
    "chunked": ({}, None),
    "understated-content-length": ({"Content-Length": "10"}, OVER_CAP),
}


@pytest.mark.parametrize("case", OVERSIZED.values(), ids=OVERSIZED.keys())
def test_oversized_body_is_refused(url, repos, keychain, postoffice_home, case):
    extra, body = case
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = {**guarded(csrf_of(client)), **extra}
        content = chunks_of(OVER_CAP) if body is None else body
        keychain.calls.clear()
        audit_before = audit_entries()
        request = client.build_request(
            "POST", "/api/send", content=content, headers=headers
        )
        if body is None:
            assert "content-length" not in request.headers
        else:
            assert request.headers["content-length"] == headers.get(
                "Content-Length", str(len(body))
            )
        response = client.send(request)
    assert response.status_code == 413
    assert response.json() == TOO_LARGE
    assert keychain.calls == []
    assert message_count() == 0
    assert audit_entries() == audit_before


def test_body_at_the_cap_is_sent(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    body = json.dumps(NOTE).encode().ljust(window.SEND_BODY_MAX_BYTES)
    assert len(body) == window.SEND_BODY_MAX_BYTES
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        response = client.post("/api/send", content=body, headers=headers)
    assert response.status_code == 200
    assert set(response.json()) == {"message_id"}
    assert message_count() == 1


def test_guard_comes_before_the_size_cap(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        del headers["X-Window-CSRF"]
        keychain.calls.clear()
        response = client.post("/api/send", content=OVER_CAP, headers=headers)
    assert response.status_code == 403
    assert response.text == "Refused."
    assert keychain.calls == []
    assert message_count() == 0


def test_repo_required(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(
            client,
            {"to": "claude_code", "kind": "task", "summary": "do it", "text": "x"},
        )
    assert response.status_code == 400
    answer = response.json()
    assert set(answer) == {"error", "repos"}
    assert isinstance(answer["error"], str)
    assert "needs a repo" in answer["error"]
    assert answer["repos"] == ["repo-a", "repo-b"]
    assert message_count() == 0


def test_one_letter_to_two_boxes(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(client, {**NOTE, "to": ["claude_code", "claude_desktop"]})
        mail_rows = client.get("/api/mail").json()
    assert response.status_code == 200
    message_id = response.json()["message_id"]
    assert response.json() == {"message_id": message_id}
    assert [row[0] for row in messages()] == [message_id]
    conn = db.connect()
    try:
        delivered = conn.execute(
            "SELECT recipient_box FROM deliveries WHERE message_id = ?"
            " ORDER BY recipient_box",
            (message_id,),
        ).fetchall()
    finally:
        conn.close()
    assert delivered == [("claude_code",), ("claude_desktop",)]
    listed = {
        row["recipient_box"] for row in mail_rows if row["message_id"] == message_id
    }
    assert listed == {"claude_code", "claude_desktop"}


def test_send_arguments_pass_a_list_unchanged():
    boxes = [f"box_{n}" for n in range(16)][::-1]
    body = json.dumps({**NOTE, "to": boxes}).encode()
    arguments = window.send_arguments(body)
    assert isinstance(arguments, dict)
    assert arguments["to"] == boxes
    assert arguments == {
        "to": boxes,
        "summary": NOTE["summary"],
        "parts": [{"text": NOTE["text"]}],
        "kind": NOTE["kind"],
        "repo": NOTE["repo"],
    }
    seventeen = json.dumps({**NOTE, "to": [f"box_{n}" for n in range(17)]}).encode()
    assert window.send_arguments(seventeen) == TO_LIST


def test_send_arguments_pass_response_expected_only_when_true():
    wanted = window.send_arguments(
        json.dumps({**NOTE, "response_expected": True}).encode()
    )
    assert isinstance(wanted, dict)
    assert wanted["response_expected"] is True
    for body in ({**NOTE, "response_expected": False}, NOTE):
        arguments = window.send_arguments(json.dumps(body).encode())
        assert isinstance(arguments, dict)
        assert "response_expected" not in arguments


def response_expected_of(message_id: str) -> Any:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT response_expected FROM messages WHERE message_id = ?",
            (message_id,),
        ).fetchone()
    finally:
        conn.close()
    return row[0]


def test_reply_wanted_is_sent_and_a_window_reply_clears_it(
    url, repos, keychain, postoffice_home
):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        wanted = post_send(client, {**NOTE, "response_expected": True})
        unwanted = post_send(client, {**NOTE, "response_expected": False})
        assert wanted.status_code == 200
        assert unwanted.status_code == 200
        assert response_expected_of(wanted.json()["message_id"]) == 1
        assert response_expected_of(unwanted.json()["message_id"]) is None
        rows = {
            row["message_id"]: row
            for row in client.get("/api/mail").json()
            if row["recipient_box"] == "claude_code"
        }
        assert rows[wanted.json()["message_id"]]["response_expected"] is True
        assert rows[wanted.json()["message_id"]]["owed"] is True
        assert rows[unwanted.json()["message_id"]]["response_expected"] is None

        conn = db.connect()
        try:
            asked = send(
                conn,
                "claude_code",
                to="troy",
                summary="decide",
                response_expected=True,
            )["message_id"]
        finally:
            conn.close()
        assert client.get("/api/owed").json()["to_answer"] == 1
        reply = post_send(
            client,
            {
                "to": "claude_code",
                "repo": "repo-a",
                "kind": "note",
                "summary": "Re: decide",
                "text": "Yes.",
                "in_reply_to": asked,
            },
        )
        assert reply.status_code == 200
        assert client.get("/api/owed").json()["to_answer"] == 0
        [asked_row] = [
            row for row in client.get("/api/mail").json() if row["message_id"] == asked
        ]
    assert asked_row["response_expected"] is True
    assert asked_row["owed"] is False


def test_send_arguments_keep_a_list_as_given():
    boxes = [" claude_code", "claude_desktop@repo-a", ""]
    body = json.dumps({**NOTE, "to": boxes}).encode()
    arguments = window.send_arguments(body)
    assert isinstance(arguments, dict)
    assert arguments["to"] == boxes


def test_repo_required_for_a_list(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(
            client,
            {
                "to": ["claude_desktop", "claude_code"],
                "kind": "task",
                "summary": "do it",
                "text": "x",
            },
        )
    assert response.status_code == 400
    answer = response.json()
    assert set(answer) == {"error", "repos"}
    assert answer["repos"] == ["repo-a", "repo-b"]
    assert message_count() == 0


def test_admin_letter_has_no_repo(url, repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    letter = {"to": "claude_code", "kind": "admin", "summary": "disk?", "text": "x"}
    with admitted(postoffice_home, f"{url}/mcp") as client:
        sent = post_send(client, {**letter, "repo": None})
        refused = post_send(client, {**letter, "repo": "repo-a"})
    assert sent.status_code == 200
    [row] = messages()
    assert (row[0], row[1], row[2], row[3]) == (
        sent.json()["message_id"],
        "troy",
        None,
        "admin",
    )
    assert refused.status_code == 400
    # The MCP SDK prefixes every tool error it raises; the server's text follows.
    assert refused.json() == {
        "error": "Error executing tool send:"
        " admin mail is not about a repo; leave repo empty"
    }
    assert message_count() == 1


def test_secret_rejection(url, repos, keychain, postoffice_home, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(client, {**NOTE, "text": f"token {GITHUB_TOKEN}"})
    assert response.status_code == 400
    assert set(response.json()) == {"error"}
    assert "secret detected (github_token)" in response.json()["error"]
    assert message_count() == 0
    assert ("troy", "send_rejected", None, "pattern=github_token") in audit_entries()
    assert_no_leak(keychain.token, response, caplog, capsys)


def test_server_down(keychain, postoffice_home, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    keychain.token = issue("troy")
    server_url = f"http://127.0.0.1:{free_port()}/mcp"
    with admitted(postoffice_home, server_url) as client:
        response = post_send(client, NOTE)
    assert response.status_code == 503
    assert response.json() == {
        "error": f"The post office server isn't answering at {server_url}."
    }
    assert message_count() == 0
    assert_no_leak(keychain.token, response, caplog, capsys)


def test_server_down_strips_userinfo(keychain, postoffice_home, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    keychain.token = issue("troy")
    port = free_port()
    server_url = f"http://po-owner:s3cret-pw@127.0.0.1:{port}/mcp"
    with admitted(postoffice_home, server_url) as client:
        response = post_send(client, NOTE)
    assert response.status_code == 503
    assert response.json() == {
        "error": f"The post office server isn't answering at "
        f"http://127.0.0.1:{port}/mcp."
    }
    assert message_count() == 0
    formatter = logging.Formatter()
    captured = capsys.readouterr()
    for secret in ("po-owner", "s3cret-pw", keychain.token):
        assert secret not in response.text
        assert secret not in str(response.headers)
        for record in caplog.records:
            assert secret not in formatter.format(record)
        assert secret not in caplog.text
        assert secret not in captured.out
        assert secret not in captured.err


def test_send_through_userinfo_url_drops_it(
    url, repos, keychain, postoffice_home, caplog, capsys
):
    caplog.set_level(logging.DEBUG)
    keychain.token = issue("troy")
    server_url = url.replace("http://", "http://po-owner:s3cret-pw@", 1) + "/mcp"
    with admitted(postoffice_home, server_url) as client:
        response = post_send(client, NOTE)
    assert response.status_code == 200
    message_id = response.json()["message_id"]
    [stored] = messages()
    assert stored[:2] == (message_id, "troy")
    formatter = logging.Formatter()
    captured = capsys.readouterr()
    for secret in ("po-owner", "s3cret-pw", keychain.token):
        assert secret not in response.text
        assert secret not in str(response.headers)
        for record in caplog.records:
            assert secret not in formatter.format(record)
        assert secret not in caplog.text
        assert secret not in captured.out
        assert secret not in captured.err


def test_no_token(url, keychain, postoffice_home, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    troy = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(client, NOTE)
        session = client.get("/api/session").json()
    assert response.status_code == 503
    assert response.json() == {"error": NO_TOKEN}
    assert message_count() == 0
    assert session["can_send"] is False
    assert session["reason"] == NO_TOKEN
    assert_no_leak(troy, response, caplog, capsys)


def test_refused_token(url, keychain, postoffice_home, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    keychain.token = issue("troy")
    conn = db.connect()
    try:
        with conn:
            auth.revoke(conn, auth.hash_token(keychain.token)[:8])
    finally:
        conn.close()
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(client, NOTE)
    assert response.status_code == 503
    assert response.json() == {"error": TOKEN_REFUSED}
    assert message_count() == 0
    assert_no_leak(keychain.token, response, caplog, capsys)


def test_env_vars_are_ignored(url, repos, keychain, postoffice_home, monkeypatch):
    monkeypatch.setenv("POSTOFFICE_TOKEN", issue("claude_code"))
    monkeypatch.setenv("POSTOFFICE_BOX", "claude_code")
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_send(client, NOTE)
    assert response.status_code == 200
    [stored] = messages()
    assert stored[1] == "troy"
    assert keychain.calls
    for argv in keychain.calls:
        assert argv[argv.index("-a") + 1] == "troy"


def test_session_endpoint(keychain, postoffice_home):
    keychain.token = issue("troy")
    window_url = "http://127.0.0.1:1/mcp"
    with admitted(postoffice_home, window_url) as client:
        first = client.get("/api/session")
        second = client.get("/api/session")
        assert first.status_code == 200
        assert keychain.token not in first.text
        state = first.json()
        assert set(state) == {"csrf", "can_send", "reason"}
        assert isinstance(state["csrf"], str) and state["csrf"]
        assert second.json()["csrf"] == state["csrf"]
        assert state["can_send"] is True
        assert state["reason"] is None
        execute("UPDATE boxes SET active = 0 WHERE box_id = 'troy'")
        inactive = client.get("/api/session")
        assert inactive.json() == {
            "csrf": state["csrf"],
            "can_send": False,
            "reason": INACTIVE,
        }
        assert keychain.token not in inactive.text
        client.cookies.clear()
        refused = client.get("/api/session")
        assert refused.status_code == 401
        assert refused.text == ADMIT
    with admitted(postoffice_home, window_url) as other:
        assert csrf_of(other) != state["csrf"]


def test_repos_endpoint(repos, postoffice_home):
    with admitted(postoffice_home, "http://127.0.0.1:1/mcp") as client:
        response = client.get("/api/repos")
        assert response.status_code == 200
        assert response.json() == [
            {"repo_id": "repo-a", "description": "repo-a repo"},
            {"repo_id": "repo-b", "description": "repo-b repo"},
        ]
        client.cookies.clear()
        refused = client.get("/api/repos")
        assert refused.status_code == 401
        assert refused.text == ADMIT


def test_repos_endpoint_lists_active_repos_only(repos, postoffice_home):
    with admitted(postoffice_home, "http://127.0.0.1:1/mcp") as client:
        assert cli.main(["admin", "deactivate-repo", "repo-a"]) == 0
        assert client.get("/api/repos").json() == [
            {"repo_id": "repo-b", "description": "repo-b repo"}
        ]
        assert cli.main(["admin", "reactivate-repo", "repo-a"]) == 0
        assert client.get("/api/repos").json() == [
            {"repo_id": "repo-a", "description": "repo-a repo"},
            {"repo_id": "repo-b", "description": "repo-b repo"},
        ]


def test_session_and_repos_do_not_change_the_store(repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    before = snapshot(postoffice_home)
    with admitted(postoffice_home, "http://127.0.0.1:1/mcp") as client:
        assert client.get("/api/session").status_code == 200
        assert client.get("/api/repos").status_code == 200
        after = snapshot(postoffice_home)
    assert after == before


def test_send_is_post_only(keychain, postoffice_home):
    db.connect().close()
    with admitted(postoffice_home, "http://127.0.0.1:1/mcp") as client:
        assert client.get("/api/send").status_code == 405
    assert keychain.calls == []


def test_csrf_is_never_in_the_audit_log(repos, keychain, postoffice_home):
    keychain.token = issue("troy")
    with admitted(postoffice_home, "http://127.0.0.1:1/mcp") as client:
        csrf = csrf_of(client)
    for row in audit_entries():
        assert csrf not in json.dumps(row)
    conn = sqlite3.connect(postoffice_home / "postoffice.db")
    try:
        dumped = json.dumps(conn.execute("SELECT * FROM audit_log").fetchall())
    finally:
        conn.close()
    assert csrf not in dumped


# --- Ack -----------------------------------------------------------------------


def post_ack(client: Any, body: Any) -> Any:
    csrf = csrf_of(client)
    response: httpx.Response = client.post(
        "/api/ack", content=json.dumps(body), headers=guarded(csrf)
    )
    return response


def letter_to(recipient: str, sender: str = "claude_desktop") -> str:
    conn = db.connect()
    try:
        return str(
            send(conn, sender, to=recipient, summary="for the window")["message_id"]
        )
    finally:
        conn.close()


def acked_at(message_id: str, recipient: str) -> Any:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT acked_at FROM deliveries WHERE message_id = ? AND recipient_box = ?",
            (message_id, recipient),
        ).fetchone()
    finally:
        conn.close()
    return row[0]


def test_ack_marks_troys_copy_handled(url, keychain, postoffice_home, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    keychain.token = issue("troy")
    message_id = letter_to("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_ack(client, {"message_id": message_id})
        listed = client.get("/api/mail").json()
    assert response.status_code == 200
    assert response.json() == {"message_id": message_id, "acked": True}
    assert acked_at(message_id, "troy") is not None
    assert ("troy", "ack", message_id, None) in audit_entries()
    [row] = [item for item in listed if item["message_id"] == message_id]
    assert row["acked_at"] is not None
    assert_no_leak(keychain.token, response, caplog, capsys)


def test_a_repeat_ack_changes_nothing(url, keychain, postoffice_home):
    keychain.token = issue("troy")
    message_id = letter_to("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        assert post_ack(client, {"message_id": message_id}).status_code == 200
        first = acked_at(message_id, "troy")
        assert post_ack(client, {"message_id": message_id}).status_code == 200
    assert acked_at(message_id, "troy") == first


def test_ack_reaches_only_troys_own_mail(url, keychain, postoffice_home):
    keychain.token = issue("troy")
    message_id = letter_to("claude_code")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_ack(client, {"message_id": message_id})
    assert response.status_code == 400
    # The MCP SDK prefixes every tool error it raises; the server's text follows.
    assert response.json() == {"error": "Error executing tool ack: message not found"}
    assert acked_at(message_id, "claude_code") is None


@pytest.mark.parametrize(
    "body",
    [{}, {"message_id": 7}, {"message_id": "not-a-ulid"}, {"message_id": None}],
)
def test_ack_needs_a_message_id(url, keychain, postoffice_home, body):
    keychain.token = issue("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        csrf = csrf_of(client)
        before = len(keychain.calls)
        response = client.post(
            "/api/ack", content=json.dumps(body), headers=guarded(csrf)
        )
    assert response.status_code == 400
    assert response.json() == {"error": window.ACK_ID}
    assert len(keychain.calls) == before


@pytest.mark.parametrize("drop", ["X-Window-CSRF", "Origin", "Content-Type"])
def test_ack_is_guarded_like_send(url, keychain, postoffice_home, drop):
    keychain.token = issue("troy")
    message_id = letter_to("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        headers = guarded(csrf_of(client))
        del headers[drop]
        before = len(keychain.calls)
        response = client.post(
            "/api/ack", content=json.dumps({"message_id": message_id}), headers=headers
        )
    assert response.status_code == 403
    assert response.text == "Refused."
    assert len(keychain.calls) == before
    assert acked_at(message_id, "troy") is None


def test_ack_without_a_token(url, keychain, postoffice_home):
    message_id = letter_to("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_ack(client, {"message_id": message_id})
    assert response.status_code == 503
    assert response.json() == {"error": NO_TOKEN}
    assert acked_at(message_id, "troy") is None


def test_ack_with_a_refused_token(url, keychain, postoffice_home):
    keychain.token = issue("troy")
    conn = db.connect()
    try:
        with conn:
            auth.revoke(conn, auth.hash_token(keychain.token)[:8])
    finally:
        conn.close()
    message_id = letter_to("troy")
    with admitted(postoffice_home, f"{url}/mcp") as client:
        response = post_ack(client, {"message_id": message_id})
    assert response.status_code == 503
    assert response.json() == {"error": TOKEN_REFUSED}


def test_ack_with_the_server_down(keychain, postoffice_home):
    keychain.token = issue("troy")
    message_id = letter_to("troy")
    server_url = f"http://127.0.0.1:{free_port()}/mcp"
    with admitted(postoffice_home, server_url) as client:
        response = post_ack(client, {"message_id": message_id})
    assert response.status_code == 503
    assert response.json() == {
        "error": f"The post office server isn't answering at {server_url}."
    }
    assert acked_at(message_id, "troy") is None
