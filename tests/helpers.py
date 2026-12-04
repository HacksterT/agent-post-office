"""Shared helpers: tokens, direct SQL, repos, direct mail, servers and MCP sessions.

The fixtures (`url`, `conn`, `repos`, `clock`) live in conftest.py.
"""

import hashlib
import sqlite3
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import CallToolResult, InitializeResult
from starlette.types import ASGIApp

from postoffice import auth, cli, db, mail

TEXT = [{"text": "hi"}]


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
