"""The shim in-process: userinfo in its server URL never reaches httpx's log."""

import logging

import anyio
import pytest

from postoffice import shim
from tests.helpers import issue


@pytest.mark.anyio
async def test_tool_call_through_userinfo_url_drops_it(url, postoffice_home, caplog):
    caplog.set_level(logging.INFO)
    token_value = issue("claude_code")
    server_url = url.replace("http://", "http://po-owner:s3cret-pw@", 1) + "/mcp"
    async with anyio.create_task_group() as tasks:
        instance = shim.Shim(server_url, token_value, None, {}, tasks)
        result = await instance.call_tool("whoami", {})
        tasks.cancel_scope.cancel()
    assert not result.isError
    assert result.structuredContent is not None
    assert result.structuredContent["box_id"] == "claude_code"
    formatter = logging.Formatter()
    for secret in ("po-owner", "s3cret-pw"):
        assert secret not in instance.url
        assert secret not in instance.events_url
        for record in caplog.records:
            assert secret not in formatter.format(record)
        assert secret not in caplog.text
