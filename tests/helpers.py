"""Shared end-to-end helpers: tokens, direct SQL, repos and MCP sessions.

The `url` fixture that serves the app lives in conftest.py.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import InitializeResult

from postoffice import auth, cli, db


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


async def call(
    session: ClientSession, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call a tool that must succeed and return its structured content."""
    result = await session.call_tool(name, arguments or {})
    assert not result.isError, result.content
    assert result.structuredContent is not None
    return result.structuredContent
