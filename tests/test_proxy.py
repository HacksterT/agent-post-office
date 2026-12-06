"""The shim's clients ignore proxy variables and go straight to the server."""

import json
from typing import Any

import anyio
import pytest

from postoffice import db, shim
from tests.helpers import issue, send


@pytest.mark.anyio
async def test_http_client_ignores_the_environment():
    async with shim.http_client() as client:
        assert client.trust_env is False
        assert client.follow_redirects is False
        assert client.timeout.connect == 30.0
        assert client.timeout.read == 300.0


@pytest.mark.anyio
async def test_events_ignore_proxy_variables(url, proxy):
    token_value = issue("claude_code")
    conn = db.connect()
    try:
        sent = send(conn, "troy", to="claude_code", summary="through no proxy")
    finally:
        conn.close()
    received: list[dict[str, Any]] = []
    with anyio.fail_after(10):
        async with anyio.create_task_group() as tasks:

            async def on_data(data: str) -> None:
                received.append(json.loads(data))
                tasks.cancel_scope.cancel()

            tasks.start_soon(
                shim.follow_events,
                f"{url}/events",
                {"Authorization": f"Bearer {token_value}"},
                on_data,
            )
    assert [event["message_id"] for event in received] == [sent["message_id"]]
    assert proxy.accepted == 0


@pytest.mark.anyio
async def test_tool_call_ignores_proxy_variables(url, proxy):
    token_value = issue("claude_code")
    async with anyio.create_task_group() as tasks:
        instance = shim.Shim(f"{url}/mcp", token_value, None, {}, tasks)
        result = await instance.call_tool("whoami", {})
        tasks.cancel_scope.cancel()
    assert not result.isError, result.content
    assert result.structuredContent is not None
    assert result.structuredContent["box_id"] == "claude_code"
    assert proxy.accepted == 0
