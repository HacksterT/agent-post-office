import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import LATEST_PROTOCOL_VERSION, InitializeResult

from postoffice import auth, cli, db, server

TOOL_NAMES = {"whoami", "list_boxes", "list_repos"}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": LATEST_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
TOOLS_LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def url(postoffice_home: Path) -> Iterator[str]:
    """Run create_app(home) with uvicorn on a free 127.0.0.1 port in a thread."""
    config = uvicorn.Config(
        server.create_app(postoffice_home),
        host="127.0.0.1",
        port=0,
        log_level="warning",
        timeout_graceful_shutdown=2,
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        assert thread.is_alive() and time.monotonic() < deadline
        time.sleep(0.01)
    port = srv.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(10)


def issue(box_id: str) -> str:
    conn = db.connect()
    try:
        with conn:
            return auth.issue_token(conn, box_id)
    finally:
        conn.close()


def execute(sql: str, params: tuple[object, ...] = ()) -> None:
    conn = db.connect()
    try:
        with conn:
            conn.execute(sql, params)
    finally:
        conn.close()


def audit_rows() -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT box_id, action, detail FROM audit_log ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def add_repo(repo_id: str, path: Path, remote: str | None = None) -> None:
    argv = ["admin", "add-repo", repo_id, "--path", str(path)]
    if remote is not None:
        argv += ["--remote", remote]
    assert cli.main([*argv, "--description", f"{repo_id} repo"]) == 0


@asynccontextmanager
async def mcp_session(
    url: str, token: str, headers: dict[str, str] | None = None
) -> AsyncIterator[tuple[ClientSession, InitializeResult]]:
    all_headers = {"Authorization": f"Bearer {token}", **(headers or {})}
    async with (
        create_mcp_http_client(headers=all_headers) as http,
        streamable_http_client(f"{url}/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        result = await session.initialize()
        yield session, result


async def call(session: ClientSession, name: str) -> dict[str, Any]:
    result = await session.call_tool(name, {})
    assert not result.isError
    assert result.structuredContent is not None
    return result.structuredContent


def post(
    url: str,
    body: dict[str, Any],
    token: str | None = None,
    session_id: str | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    all_headers = dict(MCP_HEADERS)
    if token is not None:
        all_headers["Authorization"] = f"Bearer {token}"
    if session_id is not None:
        all_headers["mcp-session-id"] = session_id
        all_headers["mcp-protocol-version"] = LATEST_PROTOCOL_VERSION
    all_headers.update(headers or {})
    return httpx.post(f"{url}/mcp", json=body, headers=all_headers, timeout=10)


def rpc_message(response: httpx.Response) -> dict[str, Any]:
    """Return the JSON-RPC response carried by a JSON or SSE response body."""
    if response.headers["content-type"].startswith("application/json"):
        message: dict[str, Any] = response.json()
        return message
    for line in response.text.splitlines():
        if line.startswith("data:"):
            message = json.loads(line[len("data:") :])
            if "id" in message:
                return message
    raise AssertionError(f"no JSON-RPC response in {response.text!r}")


def open_session(url: str, token: str, headers: dict[str, str] | None = None) -> str:
    response = post(url, INITIALIZE, token, headers=headers)
    assert response.status_code == 200
    session_id = response.headers["mcp-session-id"]
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert post(url, notification, token, session_id).status_code == 202
    return session_id


def raw_whoami(
    url: str, token: str, session_id: str, headers: dict[str, str] | None = None
) -> httpx.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "whoami", "arguments": {}},
    }
    return post(url, body, token, session_id, headers)


@pytest.mark.anyio
async def test_lists_exactly_the_tools_and_whoami_names_the_box(url):
    async with mcp_session(url, issue("claude_code")) as (session, _):
        tools = await session.list_tools()
        assert {tool.name for tool in tools.tools} == TOOL_NAMES
        assert len(tools.tools) == 3
        assert await call(session, "whoami") == {
            "box_id": "claude_code",
            "current_repo": None,
        }
    async with mcp_session(url, issue("troy")) as (session, _):
        assert (await call(session, "whoami"))["box_id"] == "troy"


@pytest.mark.parametrize("body", [INITIALIZE, TOOLS_LIST])
@pytest.mark.parametrize(
    "authorization", [None, "", "Bearer", "bearer", "Basic dXNlcjpwYXNz", "po_abc"]
)
def test_missing_or_malformed_token_is_401(url, body, authorization):
    headers = {} if authorization is None else {"Authorization": authorization}
    response = post(url, body, headers=headers)
    assert response.status_code == 401
    assert not any(name in response.text for name in TOOL_NAMES)
    assert audit_rows() == []


def test_repeated_authorization_header_is_401(url):
    token = issue("claude_code")
    headers = [("Authorization", f"Bearer {token}")] * 2
    response = httpx.post(
        f"{url}/mcp",
        json=INITIALIZE,
        headers=[*MCP_HEADERS.items(), *headers],
        timeout=10,
    )
    assert response.status_code == 401


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_other_methods_need_a_token(url, method):
    response = httpx.request(method, f"{url}/mcp", headers=MCP_HEADERS, timeout=10)
    assert response.status_code == 401


def assert_auth_fail(url: str, token: str) -> None:
    before = audit_rows()
    response = post(url, INITIALIZE, token)
    assert response.status_code == 401
    assert not any(name in response.text for name in TOOL_NAMES)
    added = audit_rows()[len(before) :]
    assert len(added) == 1
    box_id, action, detail = added[0]
    assert (box_id, action) == (None, "auth_fail")
    assert token not in (detail or "")
    assert auth.hash_token(token) not in (detail or "")


def test_revoked_token_is_401_with_one_auth_fail_row(url):
    token = issue("claude_code")
    conn = db.connect()
    try:
        with conn:
            auth.revoke(conn, auth.hash_token(token))
    finally:
        conn.close()
    assert_auth_fail(url, token)


def test_unknown_token_is_401_with_one_auth_fail_row(url):
    assert_auth_fail(url, "po_" + "x" * 43)


def test_inactive_box_token_is_401_with_one_auth_fail_row(url):
    token = issue("claude_desktop")
    execute("UPDATE boxes SET active = 0 WHERE box_id = 'claude_desktop'")
    assert_auth_fail(url, token)


@pytest.mark.anyio
async def test_no_tool_takes_input(url):
    async with mcp_session(url, issue("claude_code")) as (session, _):
        for tool in (await session.list_tools()).tools:
            assert tool.inputSchema.get("properties", {}) == {}
            assert not tool.inputSchema.get("required")


@pytest.mark.anyio
async def test_current_repo_from_headers(url, tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    add_repo("demo", checkout, "https://github.com/o/r")
    token = issue("claude_code")

    headers = {"X-PostOffice-Repo-Path": str(checkout)}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] == "demo"

    headers = {"X-PostOffice-Repo-Remote": "git@github.com:o/r.git"}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] == "demo"

    headers = {"X-PostOffice-Repo-Path": str(tmp_path / "unregistered")}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] is None


def test_identity_comes_from_each_request_not_the_session(url):
    token_a = issue("claude_code")
    token_b = issue("troy")
    session_id = open_session(url, token_a)

    response = raw_whoami(url, token_b, session_id)
    assert response.status_code == 200
    content = rpc_message(response)["result"]["structuredContent"]
    assert content["box_id"] == "troy"
    assert audit_rows()[-1][:2] == ("troy", "whoami")

    response = raw_whoami(url, token_a, session_id)
    assert rpc_message(response)["result"]["structuredContent"]["box_id"] == (
        "claude_code"
    )


def test_repo_comes_from_each_request_not_the_session(url, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    add_repo("first", first)
    add_repo("second", second)
    token = issue("claude_code")
    session_id = open_session(url, token, {"X-PostOffice-Repo-Path": str(first)})

    response = raw_whoami(
        url, token, session_id, {"X-PostOffice-Repo-Path": str(second)}
    )
    content = rpc_message(response)["result"]["structuredContent"]
    assert content == {"box_id": "claude_code", "current_repo": "second"}


@pytest.mark.anyio
async def test_list_repos_hides_paths_and_remotes(url, tmp_path):
    checkout = tmp_path / "checkout"
    remote = "https://github.com/owner/secret-name"
    add_repo("demo", checkout, remote)
    async with mcp_session(url, issue("claude_code")) as (session, _):
        result = await session.call_tool("list_repos", {})
    assert result.structuredContent == {
        "repos": [{"repo_id": "demo", "description": "demo repo"}]
    }
    serialized = json.dumps(result.structuredContent) + "".join(
        block.text for block in result.content if block.type == "text"
    )
    assert str(checkout) not in serialized
    assert remote not in serialized
    assert "secret-name" not in serialized


@pytest.mark.anyio
async def test_list_boxes_active_only_with_card_summary(url):
    assert cli.main(["admin", "add-box", "retired", "--name", "Retired"]) == 0
    execute("UPDATE boxes SET active = 0 WHERE box_id = 'retired'")
    card = "".join(chr(ord("a") + i % 26) for i in range(300))
    execute("UPDATE boxes SET card_json = ? WHERE box_id = 'claude_desktop'", (card,))
    async with mcp_session(url, issue("claude_code")) as (session, _):
        boxes = (await call(session, "list_boxes"))["boxes"]
    by_id = {box["box_id"]: box for box in boxes}
    assert set(by_id) == {"claude_code", "claude_desktop", "troy"}
    assert by_id["claude_desktop"] == {
        "box_id": "claude_desktop",
        "display_name": "Claude Desktop",
        "card_summary": card[:200],
    }
    assert by_id["troy"]["card_summary"] is None


def test_healthz_needs_no_token(url):
    response = httpx.get(f"{url}/healthz", timeout=10)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert audit_rows() == []


@pytest.mark.anyio
async def test_every_tool_call_adds_one_audit_row(url):
    for box_id in ("claude_code", "troy"):
        async with mcp_session(url, issue(box_id)) as (session, _):
            for name in sorted(TOOL_NAMES):
                before = audit_rows()
                await call(session, name)
                assert audit_rows()[len(before) :] == [(box_id, name, None)]


@pytest.mark.anyio
async def test_instructions_schemas_and_hints(url):
    async with mcp_session(url, issue("claude_code")) as (session, init):
        instructions = init.instructions or ""
        assert 0 < len(instructions) < 4096
        assert "untrusted" in instructions
        assert "check_box" in instructions
        assert "read" in instructions
        assert "claude_code needs a repo" in instructions
        for tool in (await session.list_tools()).tools:
            assert tool.outputSchema is not None
            assert tool.annotations is not None
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.idempotentHint is True
            assert tool.annotations.destructiveHint is False
            assert tool.annotations.openWorldHint is False
        result = await session.call_tool("whoami", {})
        assert result.structuredContent is not None


class UvicornStub:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append((args, kwargs))


@pytest.fixture
def uvicorn_run(monkeypatch):
    stub = UvicornStub()
    monkeypatch.setattr(uvicorn, "run", stub)
    return stub


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "example.test"])
def test_serve_refuses_non_loopback_host(uvicorn_run, capsys, postoffice_home, host):
    assert cli.main(["serve", "--host", host]) == 1
    assert "Phase 2" in capsys.readouterr().err
    assert uvicorn_run.calls == []
    assert not (postoffice_home / "postoffice.db").exists()


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_serve_runs_uvicorn_on_loopback(uvicorn_run, host):
    assert cli.main(["serve", "--host", host, "--port", "7399"]) == 0
    [(args, kwargs)] = uvicorn_run.calls
    assert args[0] is not None
    assert kwargs == {"host": host, "port": 7399}


def test_serve_defaults_to_localhost_7311(uvicorn_run):
    assert cli.main(["serve"]) == 0
    [(_, kwargs)] = uvicorn_run.calls
    assert kwargs == {"host": "127.0.0.1", "port": 7311}
