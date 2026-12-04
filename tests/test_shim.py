"""The stdio shim end to end: `postoffice shim` as a subprocess, the server in-process.

Every shim runs with an explicit env whose PATH starts with a fake `security`,
so no test reads the real Keychain, and with POSTOFFICE_HOME pointing at a
directory the shim must never create.
"""

import json
import os
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TextIO

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.context import RequestContext
from mcp.types import (
    CallToolResult,
    ElicitRequestParams,
    ElicitResult,
    ServerNotification,
    ToolListChangedNotification,
)

from postoffice import db, server
from postoffice.shim import TOOL_NAMES
from tests.helpers import add_repo, call, issue, mcp_session, serve, text_of

POSTOFFICE = str(Path(sys.executable).parent / "postoffice")
NOT_FOUND_SECURITY = "#!/bin/sh\nexit 44\n"
# Prints $FAKE_KEYCHAIN_TOKEN only for the account the test expects.
FAKE_SECURITY = """#!/bin/sh
[ "$1 $2 $3 $4 $6" = "find-generic-password -s postoffice -a -w" ] || exit 45
[ "$5" = "$EXPECT_BOX" ] || exit 44
printf '%s\\n' "$FAKE_KEYCHAIN_TOKEN"
"""
INLINE_LIMIT = 65536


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

    @asynccontextmanager
    async def session(
        self, cwd: Path, *args: str, **client: Any
    ) -> AsyncIterator[ClientSession]:
        params = StdioServerParameters(
            command=POSTOFFICE, args=["shim", *args], env=self.env, cwd=cwd
        )
        async with (
            stdio_client(params, errlog=self.log) as (read, write),
            ClientSession(read, write, **client) as session,
        ):
            await session.initialize()
            yield session

    async def call(
        self, session: ClientSession, name: str, arguments: dict[str, Any] | None = None
    ) -> CallToolResult:
        return self.check(await session.call_tool(name, arguments or {}))


@pytest.fixture
def shim(tmp_path: Path) -> Iterator[Shim]:
    with open(tmp_path / "shim-stderr.log", "w+") as log:
        runner = Shim(tmp_path, log)
        yield runner
        log.flush()
        log.seek(0)
        stderr = log.read()
    for secret in runner.secrets:
        assert secret not in stderr
    assert not runner.home.exists()


def git_init(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    return path


@pytest.fixture
def repo_a(tmp_path: Path) -> Path:
    """A git checkout registered as repo-a, with repo-b registered beside it."""
    checkout = git_init(tmp_path / "checkouts" / "repo-a")
    (checkout / "docs").mkdir()
    add_repo("repo-a", checkout)
    add_repo("repo-b", git_init(tmp_path / "checkouts" / "repo-b"))
    return checkout


@pytest.fixture
def plain_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "plain"
    directory.mkdir()
    return directory


def message_count() -> int:
    conn = db.connect()
    try:
        count: int = conn.execute("SELECT count(*) FROM messages").fetchone()[0]
        return count
    finally:
        conn.close()


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


async def deliver_file(url: str, content: str) -> str:
    """Upload `content` as troy and send it to claude_code; return its blob id."""
    async with mcp_session(url, issue("troy")) as (session, _):
        stored = await call(
            session,
            "put_file",
            {"filename": "notes.md", "media_type": "text/markdown", "content": content},
        )
        await call(
            session,
            "send",
            {
                "to": "claude_code",
                "summary": "file attached",
                "parts": [{"url": f"blob:sha256:{stored['blob_id']}"}],
            },
        )
    blob_id: str = stored["blob_id"]
    return blob_id


@pytest.mark.anyio
async def test_tools_and_whoami_in_a_repo(url, repo_a, shim):
    token = shim.token()
    shim.env["POSTOFFICE_TOKEN"] = token
    async with mcp_session(url, token) as (direct, _):
        served = {tool.name: tool for tool in (await direct.list_tools()).tools}
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        listed = {tool.name: tool for tool in (await session.list_tools()).tools}
        whoami = await shim.call(session, "whoami")
    assert set(listed) == set(served) == set(TOOL_NAMES)
    for name, tool in listed.items():
        if name != "get_file":
            assert tool == served[name]
    get_file = listed["get_file"]
    properties = get_file.inputSchema["properties"]
    assert properties["save_to"]["type"] == "string"
    assert properties["overwrite"] == {
        "type": "boolean",
        "default": False,
        "description": properties["overwrite"]["description"],
    }
    assert get_file.inputSchema["required"] == ["blob_id"]
    assert get_file.outputSchema is None
    assert get_file.annotations is not None
    assert get_file.annotations.readOnlyHint is False
    assert get_file.annotations.destructiveHint is True
    assert get_file.description is not None
    assert get_file.description.startswith(served["get_file"].description or "")
    assert "save_to" in get_file.description
    assert whoami.structuredContent == {
        "box_id": "claude_code",
        "current_repo": "repo-a",
    }


@pytest.mark.anyio
async def test_server_url_from_env(url, repo_a, shim):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    async with shim.session(repo_a) as session:
        whoami = await shim.call(session, "whoami")
    assert whoami.structuredContent == {
        "box_id": "claude_code",
        "current_repo": "repo-a",
    }


@pytest.mark.anyio
async def test_outside_a_repo_current_repo_is_null(url, repo_a, plain_dir, shim):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    async with shim.session(plain_dir, "--server", f"{url}/mcp") as session:
        whoami = await shim.call(session, "whoami")
    assert whoami.structuredContent == {"box_id": "claude_code", "current_repo": None}


@pytest.mark.anyio
async def test_keychain_token_for_postoffice_box(url, repo_a, shim):
    shim.fake_security(FAKE_SECURITY)
    shim.env.update(
        POSTOFFICE_BOX="troy", EXPECT_BOX="troy", FAKE_KEYCHAIN_TOKEN=shim.token("troy")
    )
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        whoami = await shim.call(session, "whoami")
    assert whoami.structuredContent == {"box_id": "troy", "current_repo": "repo-a"}


@pytest.mark.anyio
async def test_keychain_default_box_is_claude_code(url, repo_a, shim):
    shim.fake_security(FAKE_SECURITY)
    shim.env.update(EXPECT_BOX="claude_code", FAKE_KEYCHAIN_TOKEN=shim.token())
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        whoami = await shim.call(session, "whoami")
    assert whoami.structuredContent == {
        "box_id": "claude_code",
        "current_repo": "repo-a",
    }


@pytest.mark.anyio
@pytest.mark.parametrize("box", [None, "troy"])
async def test_no_token(url, repo_a, shim, box):
    if box is not None:
        shim.env["POSTOFFICE_BOX"] = box
    message = (
        "postoffice: no token (set POSTOFFICE_TOKEN, or run:"
        f" postoffice admin issue-token {box or 'claude_code'} --keychain)"
    )
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        listed = [tool.name for tool in (await session.list_tools()).tools]
        results = [
            await shim.call(session, "whoami"),
            await shim.call(session, "list_boxes"),
            await shim.call(session, "get_file", {"blob_id": "0" * 64}),
        ]
    assert sorted(listed) == sorted(TOOL_NAMES)
    for result in results:
        assert result.isError
        assert text_of(result) == message


@pytest.mark.anyio
async def test_server_down_then_up(postoffice_home, repo_a, shim):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    port = free_port()
    endpoint = f"http://127.0.0.1:{port}/mcp"
    changed = anyio.Event()

    async def on_message(message: Any) -> None:
        if isinstance(message, ServerNotification) and isinstance(
            message.root, ToolListChangedNotification
        ):
            changed.set()

    async with shim.session(
        repo_a, "--server", endpoint, message_handler=on_message
    ) as session:
        fallback = {tool.name: tool for tool in (await session.list_tools()).tools}
        down = await shim.call(session, "whoami")
        assert down.isError
        assert text_of(down) == f"postoffice server not reachable at {endpoint}"
        assert not changed.is_set()
        with serve(server.create_app(postoffice_home), port=port):
            up = await shim.call(session, "whoami")
            with anyio.fail_after(10):
                await changed.wait()
            relisted = {tool.name: tool for tool in (await session.list_tools()).tools}
        gone = await shim.call(session, "whoami")
    assert sorted(fallback) == sorted(TOOL_NAMES)
    assert all(tool.outputSchema is None for tool in fallback.values())
    assert fallback["whoami"].inputSchema == {"type": "object"}
    assert set(fallback["get_file"].inputSchema["properties"]) == {
        "save_to",
        "overwrite",
    }
    assert up.structuredContent == {"box_id": "claude_code", "current_repo": "repo-a"}
    assert relisted["whoami"].outputSchema is not None
    assert gone.isError
    assert text_of(gone) == f"postoffice server not reachable at {endpoint}"


@pytest.mark.anyio
async def test_rejected_token_reads_as_not_reachable(url, repo_a, shim):
    shim.env["POSTOFFICE_TOKEN"] = "made-up-token-that-the-server-rejects"
    shim.secrets.append(shim.env["POSTOFFICE_TOKEN"])
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        result = await shim.call(session, "whoami")
    assert result.isError
    assert text_of(result) == f"postoffice server not reachable at {url}/mcp"


@pytest.mark.anyio
async def test_save_to_writes_the_file(url, repo_a, shim):
    content = "# Received\n\nCafé notes, written to disk.\n"
    blob_id = await deliver_file(url, content)
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        saved = await shim.call(
            session, "get_file", {"blob_id": blob_id, "save_to": "docs/received.md"}
        )
    size = len(content.encode())
    assert not saved.isError
    assert saved.structuredContent == {
        "saved_to": "docs/received.md",
        "size_bytes": size,
    }
    assert json.loads(text_of(saved)) == saved.structuredContent
    assert "Café" not in saved.model_dump_json()
    assert (repo_a / "docs" / "received.md").read_bytes() == content.encode()


@pytest.mark.anyio
async def test_save_to_refusals_end_to_end(url, repo_a, plain_dir, shim):
    blob_id = await deliver_file(url, "new content\n")
    existing = repo_a / "docs" / "existing.md"
    existing.write_bytes(b"old\n")
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        outside = await shim.call(
            session, "get_file", {"blob_id": blob_id, "save_to": "../outside.md"}
        )
        kept = await shim.call(
            session, "get_file", {"blob_id": blob_id, "save_to": "docs/existing.md"}
        )
        assert existing.read_bytes() == b"old\n"
        replaced = await shim.call(
            session,
            "get_file",
            {"blob_id": blob_id, "save_to": "docs/existing.md", "overwrite": True},
        )
    async with shim.session(plain_dir, "--server", f"{url}/mcp") as session:
        no_repo = await shim.call(
            session, "get_file", {"blob_id": blob_id, "save_to": "received.md"}
        )
    assert outside.isError and "outside the repo" in text_of(outside)
    assert not (repo_a.parent / "outside.md").exists()
    assert kept.isError and "overwrite" in text_of(kept)
    assert not replaced.isError
    assert existing.read_bytes() == b"new content\n"
    assert no_repo.isError and "git repo" in text_of(no_repo)
    assert os.listdir(plain_dir) == []


@pytest.mark.anyio
async def test_save_to_passes_server_errors_through(url, repo_a, shim):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        result = await shim.call(
            session, "get_file", {"blob_id": "0" * 64, "save_to": "docs/x.md"}
        )
    assert result.isError
    assert "message not found" in text_of(result)
    assert not (repo_a / "docs" / "x.md").exists()


@pytest.mark.anyio
async def test_inline_cap(url, repo_a, shim):
    line = "0123456789abcdef" * 4 + "\n"
    big = (line * (102400 // len(line) + 1))[:102400]
    edge = (line * (INLINE_LIMIT // len(line) + 1))[:INLINE_LIMIT]
    big_id = await deliver_file(url, big)
    edge_id = await deliver_file(url, edge)
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        refused = await shim.call(session, "get_file", {"blob_id": big_id})
        saved = await shim.call(
            session, "get_file", {"blob_id": big_id, "save_to": "docs/big.md"}
        )
        inline = await shim.call(session, "get_file", {"blob_id": edge_id})
    assert refused.isError
    assert "save_to" in text_of(refused)
    assert "102400" in text_of(refused) and str(INLINE_LIMIT) in text_of(refused)
    assert line not in refused.model_dump_json()
    assert saved.structuredContent == {"saved_to": "docs/big.md", "size_bytes": 102400}
    assert (repo_a / "docs" / "big.md").read_bytes() == big.encode()
    assert not inline.isError
    assert inline.structuredContent is not None
    assert inline.structuredContent["content"] == edge


TASK = {
    "to": "claude_code",
    "kind": "task",
    "summary": "do it",
    "parts": [{"text": "x"}],
}


def elicitor(action: str, answer: dict[str, Any] | None, seen: list[Any]) -> Any:
    async def callback(
        context: RequestContext[ClientSession, Any], params: ElicitRequestParams
    ) -> ElicitResult:
        seen.append(params)
        return ElicitResult(action=action, content=answer)  # type: ignore[arg-type]

    return callback


@pytest.mark.anyio
async def test_elicitation_accept_retries_with_the_repo(url, repo_a, shim):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    seen: list[Any] = []
    callback = elicitor("accept", {"repo": "repo-a"}, seen)
    async with shim.session(
        repo_a, "--server", f"{url}/mcp", elicitation_callback=callback
    ) as session:
        result = await shim.call(session, "send", TASK)
    assert not result.isError
    [params] = seen
    assert params.message == "Which repo is this task for?"
    schema = params.requestedSchema
    assert schema["required"] == ["repo"]
    assert schema["properties"]["repo"]["type"] == "string"
    assert schema["properties"]["repo"]["enum"] == ["repo-a", "repo-b"]
    assert result.structuredContent is not None
    message_id = result.structuredContent["message_id"]
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT recipient_box, recipient_repo FROM deliveries WHERE message_id = ?",
            (message_id,),
        ).fetchall()
    finally:
        conn.close()
    assert rows == [("claude_code", "repo-a")]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("action", "answer"),
    [("decline", None), ("cancel", None), ("accept", {"repo": "repo-z"})],
)
async def test_elicitation_without_a_choice_sends_nothing(
    url, repo_a, shim, action, answer
):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    seen: list[Any] = []
    before = message_count()
    callback = elicitor(action, answer, seen)
    async with shim.session(
        repo_a, "--server", f"{url}/mcp", elicitation_callback=callback
    ) as session:
        result = await shim.call(session, "send", TASK)
    assert len(seen) == 1
    assert result.isError
    assert text_of(result) == "send cancelled: no repo chosen"
    assert message_count() == before


@pytest.mark.anyio
async def test_without_elicitation_repo_required_comes_back(url, repo_a, shim):
    token = shim.token()
    shim.env["POSTOFFICE_TOKEN"] = token
    async with mcp_session(url, token) as (direct, _):
        expected = await direct.call_tool("send", TASK)
    async with shim.session(repo_a, "--server", f"{url}/mcp") as session:
        result = await shim.call(session, "send", TASK)
    assert result.isError
    assert result.structuredContent == {
        "error": "repo_required",
        "box": "claude_code",
        "repos": ["repo-a", "repo-b"],
    }
    assert result == expected
    assert message_count() == 0


async def read_line(stream: Any, buffer: bytearray) -> dict[str, Any]:
    while b"\n" not in buffer:
        buffer.extend(await stream.receive())
    line, _, rest = bytes(buffer).partition(b"\n")
    buffer[:] = rest
    parsed: dict[str, Any] = json.loads(line)
    return parsed


@pytest.mark.anyio
async def test_discover_probe_then_initialize(plain_dir, shim):
    env = {**os.environ, **shim.env}
    env.pop("POSTOFFICE_TOKEN", None)
    discover = {"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {}}
    initialize = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "clientInfo": {"name": "probe", "version": "0"},
        },
    }
    async with await anyio.open_process(
        [POSTOFFICE, "shim"], cwd=plain_dir, env=env, stderr=shim.log
    ) as process:
        assert process.stdin is not None and process.stdout is not None
        buffer = bytearray()
        with anyio.fail_after(20):
            await process.stdin.send(json.dumps(discover).encode() + b"\n")
            probed = await read_line(process.stdout, buffer)
            await process.stdin.send(json.dumps(initialize).encode() + b"\n")
            initialized = await read_line(process.stdout, buffer)
        assert process.returncode is None
        await process.stdin.aclose()
        with anyio.fail_after(20):
            await process.wait()
    assert probed["id"] == 1
    assert "error" in probed and "result" not in probed
    assert initialized["id"] == 2
    assert initialized["result"]["protocolVersion"] < "2026-07-28"


def test_shim_never_opens_the_store(shim, plain_dir):
    """Without a client the shim exits on end of input, creating no data home."""
    env = {**os.environ, **shim.env}
    env.pop("POSTOFFICE_TOKEN", None)
    finished = subprocess.run(
        [POSTOFFICE, "shim"],
        cwd=plain_dir,
        env=env,
        input=b"",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert finished.returncode == 0
    assert not shim.home.exists()
