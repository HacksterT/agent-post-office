"""Shared helpers: tokens, direct SQL, repos, direct mail, servers, MCP sessions and shims.

The fixtures (`url`, `conn`, `repos`, `clock`, `shim`, `repo_a`,
`plain_dir`) live in conftest.py.
"""

import hashlib
import json
import math
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, TextIO

import anyio
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.shared.message import SessionMessage
from mcp.types import CallToolResult, InitializeResult, JSONRPCNotification
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from postoffice import auth, cli, db, mail

TEXT = [{"text": "hi"}]
POSTOFFICE = str(Path(sys.executable).parent / "postoffice")
NOT_FOUND_SECURITY = "#!/bin/sh\nexit 44\n"
# Prints $FAKE_KEYCHAIN_TOKEN only for the account the test expects.
FAKE_SECURITY = """#!/bin/sh
[ "$1 $2 $3 $4 $6" = "find-generic-password -s postoffice -a -w" ] || exit 45
[ "$5" = "$EXPECT_BOX" ] || exit 44
printf '%s\\n' "$FAKE_KEYCHAIN_TOKEN"
"""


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


def audit_entries() -> list[Any]:
    """Return every audit row as (box_id, action, message_id, detail)."""
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT box_id, action, message_id, detail FROM audit_log ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def add_repo(repo_id: str, path: Path, remote: str | None = None) -> None:
    argv = ["admin", "add-repo", repo_id, "--path", str(path)]
    if remote is not None:
        argv += ["--remote", remote]
    assert cli.main([*argv, "--description", f"{repo_id} repo"]) == 0


def send(conn: sqlite3.Connection, sender: str, **kwargs: Any) -> mail.SendResult:
    kwargs.setdefault("to", "claude_desktop")
    kwargs.setdefault("summary", "hello")
    kwargs.setdefault("parts", TEXT)
    with conn:
        return mail.send(conn, sender, **kwargs)


def deliveries(conn: sqlite3.Connection, message_id: str) -> list[Any]:
    return conn.execute(
        "SELECT recipient_box, recipient_repo, read_at, acked_at, notified_at"
        " FROM deliveries WHERE message_id = ? ORDER BY recipient_box",
        (message_id,),
    ).fetchall()


def add_blob(conn: sqlite3.Connection) -> str:
    blob_id = hashlib.sha256(b"file body").hexdigest()
    with conn:
        conn.execute(
            "INSERT INTO blobs (blob_id, filename, media_type, size_bytes,"
            " uploaded_by, created_at) VALUES (?, 'x.md', 'text/markdown', 9,"
            " 'troy', ?)",
            (blob_id, db.utc_now()),
        )
        conn.execute(
            "INSERT INTO blob_uploads (blob_id, box_id, filename, media_type,"
            " created_at) VALUES (?, 'troy', 'x.md', 'text/markdown', ?)",
            (blob_id, db.utc_now()),
        )
    return blob_id


class FakeClock:
    """A monotonic clock that only moves when the test advances it."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@contextmanager
def serve(app: ASGIApp, port: int = 0) -> Iterator[str]:
    """Run `app` with uvicorn on 127.0.0.1 in a thread; yield its URL.

    `port` 0 picks a free port.
    """
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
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
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.should_exit = True
        thread.join(10)


def without_box_header(app: ASGIApp) -> ASGIApp:
    """Wrap `app` so no response carries `X-Postoffice-Box`, like an older server."""

    async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
        async def strip(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.lower() != b"x-postoffice-box"
                ]
                message = {**message, "headers": headers}
            await send(message)

        await app(scope, receive, strip)

    return wrapped


def counting(app: ASGIApp, requests: list[tuple[str, str, bool]]) -> ASGIApp:
    """Wrap `app` to record each HTTP request as (method, path, has a session id)."""

    async def wrapped(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            session = any(key == b"mcp-session-id" for key, _ in scope["headers"])
            requests.append((scope["method"], scope["path"], session))
        await app(scope, receive, send)

    return wrapped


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


async def call(
    session: ClientSession, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call a tool that must succeed and return its structured content."""
    result = await session.call_tool(name, arguments or {})
    assert not result.isError, result.content
    assert result.structuredContent is not None
    return result.structuredContent


def text_of(result: CallToolResult) -> str:
    [block] = result.content
    assert block.type == "text"
    return block.text


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


PROXY_VARIABLES = (
    "HTTP_PROXY",
    "http_proxy",
    "HTTPS_PROXY",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
)


class ProxyListener:
    """A local TCP listener standing in for a proxy: it counts and drops connections."""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.sock.settimeout(0.05)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.accepted = 0
        self.stopped = threading.Event()

    def run(self) -> None:
        while not self.stopped.is_set():
            try:
                connection, _ = self.sock.accept()
            except TimeoutError:
                continue
            self.accepted += 1
            connection.close()


@contextmanager
def proxy_listener() -> Iterator[ProxyListener]:
    """Run a ProxyListener in a thread; yield it."""
    listener = ProxyListener()
    thread = threading.Thread(target=listener.run, daemon=True)
    thread.start()
    try:
        yield listener
    finally:
        listener.stopped.set()
        thread.join(10)
        listener.sock.close()


def git_init(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


class Shim:
    """How a test launches shims: their env, stderr and the tokens never to leak."""

    def __init__(self, tmp_path: Path, log: TextIO) -> None:
        self.tmp_path = tmp_path
        self.log = log
        self.secrets: list[str] = []
        self.bin = tmp_path / "fake-bin"
        self.bin.mkdir()
        self.fake_security(NOT_FOUND_SECURITY)
        self.home = tmp_path / "shim-home"
        self.env = {
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "POSTOFFICE_HOME": str(self.home),
        }
        self.initialized: InitializeResult | None = None

    def fake_security(self, script: str) -> None:
        path = self.bin / "security"
        path.write_text(script)
        path.chmod(0o755)

    def token(self, box_id: str = "claude_code") -> str:
        value = issue(box_id)
        self.secrets.append(value)
        return value

    def check(self, result: CallToolResult) -> CallToolResult:
        dumped = result.model_dump_json()
        for secret in self.secrets:
            assert secret not in dumped
        return result

    def stderr(self) -> str:
        self.log.flush()
        return Path(self.log.name).read_text()

    @asynccontextmanager
    async def session(
        self,
        cwd: Path,
        *args: str,
        notifications: list[JSONRPCNotification] | None = None,
        **client: Any,
    ) -> AsyncIterator[ClientSession]:
        """Run the shim and an initialized client session on it.

        `notifications`, when given, collects every JSON-RPC notification the
        shim writes, as read off the raw stream: ClientSession drops methods
        outside the SDK's ServerNotification union, such as channel events.
        """
        params = StdioServerParameters(
            command=POSTOFFICE, args=["shim", *args], env=self.env, cwd=cwd
        )
        async with stdio_client(params, errlog=self.log) as (read, write):
            tee_send, tee_read = anyio.create_memory_object_stream[
                SessionMessage | Exception
            ](math.inf)

            async def tee() -> None:
                async with tee_send:
                    async for message in read:
                        if (
                            notifications is not None
                            and isinstance(message, SessionMessage)
                            and isinstance(message.message.root, JSONRPCNotification)
                        ):
                            notifications.append(message.message.root)
                        await tee_send.send(message)

            async with anyio.create_task_group() as group:
                group.start_soon(tee)
                async with ClientSession(tee_read, write, **client) as session:
                    self.initialized = await session.initialize()
                    yield session
                group.cancel_scope.cancel()

    async def call(
        self, session: ClientSession, name: str, arguments: dict[str, Any] | None = None
    ) -> CallToolResult:
        return self.check(await session.call_tool(name, arguments or {}))


async def read_line(stream: Any, buffer: bytearray) -> dict[str, Any]:
    """Read one JSON-RPC message, a JSON line, from a process's stdout."""
    while b"\n" not in buffer:
        buffer.extend(await stream.receive())
    line, _, rest = bytes(buffer).partition(b"\n")
    buffer[:] = rest
    parsed: dict[str, Any] = json.loads(line)
    return parsed
