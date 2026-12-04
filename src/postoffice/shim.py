"""The stdio shim: a local MCP server that forwards every tool call to the post office.

`postoffice shim` runs once per agent session, in the session's working
directory. It loads the box token (`token.load_token`), detects the git repo
once at start-up, and forwards each tool call over Streamable HTTP with the
bearer token and the repo headers, returning the server's result unchanged.
Two behaviours stay local: `get_file(save_to=...)` writes a received file
into the repo, confined to it, and a `send` the server answers with
`repo_required` asks the human for the repo by elicitation and is retried
once. Without a token, or with the server down, the shim keeps running and
each tool returns an error; the next call tries the server again.
"""

import contextlib
import json
import os
import subprocess
from collections.abc import Awaitable, Callable
from pathlib import Path, PurePath
from typing import Any, TypeVar

import anyio
from anyio.abc import TaskGroup
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import NotificationOptions, Server
from mcp.server.stdio import stdio_server
from mcp.shared._httpx_utils import create_mcp_http_client
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations

from postoffice import mail, server, token

DEFAULT_URL = "http://127.0.0.1:7311/mcp"
REPO_PATH_HEADER = "X-PostOffice-Repo-Path"
REPO_REMOTE_HEADER = "X-PostOffice-Repo-Remote"
INLINE_MAX_BYTES = mail.MESSAGE_MAX_BYTES
TOOL_NAMES = (
    "whoami",
    "list_boxes",
    "list_repos",
    "send",
    "check_box",
    "read",
    "ack",
    "get_thread",
    "put_file",
    "get_file",
)
SAVE_TO_PROPERTIES: dict[str, Any] = {
    "save_to": {
        "type": "string",
        "description": "Write the file to this path, relative to the repo top level,"
        " instead of returning its content.",
    },
    "overwrite": {
        "type": "boolean",
        "default": False,
        "description": "Replace the file at save_to if it exists.",
    },
}
SAVE_TO_DOC = (
    "`save_to` writes the file into your current git repo at that path, relative"
    " to the repo top level, and returns `{saved_to, size_bytes}` instead of the"
    " content. The parent directory must exist, the path must stay inside the"
    " repo and outside `.git`, and an existing file is replaced only with"
    f" `overwrite: true`. Without `save_to`, files over {INLINE_MAX_BYTES} bytes"
    " are not returned inline: fetch them with `save_to`."
)
ELICIT_MESSAGE = "Which repo is this task for?"
CANCELLED = "send cancelled: no repo chosen"

T = TypeVar("T")


class Unreachable(Exception):
    """The server couldn't be reached, or the session to it failed."""


class SaveError(Exception):
    """A `save_to` refused. The message is returned to the agent as is."""


def git(*args: str) -> str | None:
    """Run git in the working directory; return its stdout stripped, or None."""
    try:
        result = subprocess.run(
            ["git", *args], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def detect_repo() -> tuple[str | None, dict[str, str]]:
    """Return the working directory's git top level and the repo headers for it."""
    top = git("rev-parse", "--show-toplevel")
    if top is None:
        return None, {}
    headers = {REPO_PATH_HEADER: top}
    remote = git("remote", "get-url", "origin")
    if remote is not None:
        headers[REPO_REMOTE_HEADER] = remote
    return top, headers


def resolve_save_to(top: str | None, save_to: str, overwrite: bool) -> Path:
    """Return the real path `save_to` writes to, or raise SaveError.

    `save_to` is relative to the repo top level `top`. Its real path, with
    every symlink resolved, must lie inside the real top level and outside
    `.git`, its parent directory must exist, it must not be a directory, and
    it must not exist unless `overwrite` is true.
    """
    if top is None:
        raise SaveError("save_to needs a git repo: the shim is not running in one")
    if not save_to or "\0" in save_to:
        raise SaveError("save_to must be a non-empty path relative to the repo")
    if os.path.isabs(save_to):
        raise SaveError("save_to must be relative to the repo top level")
    root = os.path.realpath(top)
    target = os.path.realpath(os.path.join(root, save_to))
    if target == root or os.path.commonpath([root, target]) != root:
        raise SaveError(f"save_to {save_to} is outside the repo")
    if PurePath(os.path.relpath(target, root)).parts[0].lower() == ".git":
        raise SaveError(f"save_to {save_to} is inside .git")
    if not os.path.isdir(os.path.dirname(target)):
        raise SaveError(f"save_to {save_to}: parent directory doesn't exist")
    if os.path.isdir(target):
        raise SaveError(f"save_to {save_to} is a directory")
    if os.path.lexists(target) and not overwrite:
        raise SaveError(f"save_to {save_to} exists; pass overwrite: true to replace it")
    return Path(target)


def write_file(target: Path, data: bytes, overwrite: bool) -> None:
    """Write `data` to `target`, never through a symlink.

    Without `overwrite` the file is created exclusively, so one that appeared
    since `resolve_save_to` is refused.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
    flags |= os.O_TRUNC if overwrite else os.O_EXCL
    try:
        fd = os.open(target, flags, 0o666)
    except FileExistsError as exc:
        raise SaveError("save_to exists; pass overwrite: true to replace it") from exc
    except OSError as exc:
        raise SaveError(f"cannot write save_to: {exc.strerror}") from exc
    with os.fdopen(fd, "wb") as file:
        file.write(data)


def error(text: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=text)], isError=True)


def structured(payload: dict[str, Any]) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structuredContent=payload,
    )


def mirror(tool: Tool) -> Tool:
    """Return the server's tool as the shim lists it: only get_file changes."""
    if tool.name != "get_file":
        return tool
    schema = dict(tool.inputSchema)
    schema["properties"] = {**schema.get("properties", {}), **SAVE_TO_PROPERTIES}
    annotations = tool.annotations or ToolAnnotations()
    return tool.model_copy(
        update={
            "description": f"{tool.description or ''}\n\n{SAVE_TO_DOC}".lstrip(),
            "inputSchema": schema,
            "outputSchema": None,
            "annotations": annotations.model_copy(
                update={"readOnlyHint": False, "destructiveHint": True}
            ),
        }
    )


def fallback_tools() -> list[Tool]:
    """Return the tools listed without the server: names only, plus get_file's options."""
    tools = [Tool(name=name, inputSchema={"type": "object"}) for name in TOOL_NAMES]
    return [mirror(tool) for tool in tools]


class Connection:
    """One upstream MCP client session, held open by its own task."""

    def __init__(self) -> None:
        self.session: ClientSession | None = None
        self.ready = anyio.Event()
        self.closed = anyio.Event()
        self.stop = anyio.Event()


class Upstream:
    """The session to the central server, opened on first use and reused.

    A failed open or call discards the session; the next call opens a new one.
    """

    def __init__(self, url: str, headers: dict[str, str], tasks: TaskGroup) -> None:
        self.url = url
        self.headers = headers
        self.tasks = tasks
        self.lock = anyio.Lock()
        self.connection: Connection | None = None

    async def hold(self, connection: Connection) -> None:
        """Open the session, then keep it open until it fails or is stopped."""
        # Transport failures arrive as exception groups whose text may name
        # the URL; none of it reaches the agent, and the shim keeps running.
        try:
            with contextlib.suppress(Exception):
                async with (
                    create_mcp_http_client(headers=self.headers) as http,
                    streamable_http_client(self.url, http_client=http) as (
                        read,
                        write,
                        _,
                    ),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    connection.session = session
                    connection.ready.set()
                    await connection.stop.wait()
        finally:
            connection.session = None
            connection.closed.set()
            connection.ready.set()

    async def connect(self) -> tuple[Connection, bool]:
        """Return the open connection and whether it was opened just now."""
        async with self.lock:
            connection = self.connection
            if connection is not None and not connection.closed.is_set():
                return connection, False
            connection = Connection()
            self.tasks.start_soon(self.hold, connection)
            await connection.ready.wait()
            if connection.session is None:
                raise Unreachable
            self.connection = connection
            return connection, True

    def discard(self, connection: Connection) -> None:
        connection.stop.set()
        if self.connection is connection:
            self.connection = None

    async def run(
        self, connection: Connection, request: Callable[[ClientSession], Awaitable[T]]
    ) -> T:
        """Make one request on the session; raise Unreachable if the session fails."""
        results: list[T] = []
        async with anyio.create_task_group() as group:

            async def watch() -> None:
                await connection.closed.wait()
                group.cancel_scope.cancel()

            group.start_soon(watch)
            session = connection.session
            if session is not None:
                # A dropped or expired session fails the request; that is
                # reported as Unreachable, never as the exception's text.
                with contextlib.suppress(Exception):
                    results.append(await request(session))
            group.cancel_scope.cancel()
        if not results:
            self.discard(connection)
            raise Unreachable
        return results[0]


class Shim:
    """The shim's state for its one stdio session."""

    def __init__(
        self,
        url: str,
        token_value: str | None,
        top: str | None,
        headers: dict[str, str],
        tasks: TaskGroup,
    ) -> None:
        self.url = url
        self.token = token_value
        self.top = top
        auth = {"Authorization": f"Bearer {token_value}"} if token_value else {}
        self.upstream = Upstream(url, {**auth, **headers}, tasks)
        self.served_fallback = False
        self.notified = False
        self.server: Server[Any, Any] = Server(
            "postoffice", instructions=server.INSTRUCTIONS
        )
        self.server.list_tools()(self.list_tools)  # type: ignore[no-untyped-call]
        self.server.call_tool(validate_input=False)(self.call_tool)

    def unreachable(self) -> CallToolResult:
        return error(f"postoffice server not reachable at {self.url}")

    async def connection(self) -> Connection:
        """Return the upstream connection, announcing the real tools once."""
        connection, opened = await self.upstream.connect()
        if opened and self.served_fallback and not self.notified:
            self.notified = True
            await self.server.request_context.session.send_tool_list_changed()
        return connection

    async def call(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        connection = await self.connection()
        return await self.upstream.run(
            connection, lambda session: session.call_tool(name, arguments)
        )

    async def list_tools(self) -> list[Tool]:
        if self.token is not None:
            try:
                connection = await self.connection()
                listed = await self.upstream.run(
                    connection, lambda session: session.list_tools()
                )
                return [mirror(tool) for tool in listed.tools]
            except Unreachable:
                pass
        self.served_fallback = True
        return fallback_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> CallToolResult:
        if self.token is None:
            return error(
                "postoffice: no token (set POSTOFFICE_TOKEN, or run:"
                f" postoffice admin issue-token {token.box_id()} --keychain)"
            )
        try:
            if name == "get_file":
                return await self.get_file(dict(arguments))
            if name == "send":
                return await self.send(arguments)
            return await self.call(name, arguments)
        except Unreachable:
            return self.unreachable()

    async def get_file(self, arguments: dict[str, Any]) -> CallToolResult:
        save_to = arguments.pop("save_to", None)
        overwrite = arguments.pop("overwrite", False)
        if not isinstance(overwrite, bool):
            return error("overwrite must be true or false")
        if save_to is None:
            result = await self.call("get_file", arguments)
            if result.isError:
                return result
            size = len(content_of(result).encode("utf-8"))
            if size > INLINE_MAX_BYTES:
                return error(
                    f"file is {size} bytes, over the {INLINE_MAX_BYTES}-byte inline"
                    " limit: call get_file again with save_to to write it into"
                    " the repo"
                )
            return result
        if not isinstance(save_to, str):
            return error("save_to must be a string")
        try:
            target = resolve_save_to(self.top, save_to, overwrite)
        except SaveError as refused:
            return error(str(refused))
        result = await self.call("get_file", arguments)
        if result.isError:
            return result
        data = content_of(result).encode("utf-8")
        try:
            write_file(target, data, overwrite)
        except SaveError as refused:
            return error(str(refused))
        assert self.top is not None
        saved_to = PurePath(os.path.relpath(target, os.path.realpath(self.top)))
        return structured({"saved_to": saved_to.as_posix(), "size_bytes": len(data)})

    async def send(self, arguments: dict[str, Any]) -> CallToolResult:
        result = await self.call("send", arguments)
        detail = result.structuredContent
        if not result.isError or not detail or detail.get("error") != "repo_required":
            return result
        session = self.server.request_context.session
        params = session.client_params
        if params is None or params.capabilities.elicitation is None:
            return result
        repos = [repo for repo in detail.get("repos", []) if isinstance(repo, str)]
        answer = await session.elicit_form(
            ELICIT_MESSAGE,
            {
                "type": "object",
                "properties": {"repo": {"type": "string", "enum": repos}},
                "required": ["repo"],
            },
        )
        chosen = (answer.content or {}).get("repo")
        if answer.action != "accept" or chosen not in repos:
            return error(CANCELLED)
        return await self.call("send", {**arguments, "repo": chosen})


def content_of(result: CallToolResult) -> str:
    """Return the `content` of a successful get_file result."""
    content = (result.structuredContent or {}).get("content")
    if not isinstance(content, str):
        raise Unreachable
    return content


async def serve(url: str) -> None:
    top, headers = detect_repo()
    async with anyio.create_task_group() as tasks:
        shim = Shim(url, token.load_token(), top, headers, tasks)
        options = shim.server.create_initialization_options(
            NotificationOptions(tools_changed=True)
        )
        async with stdio_server() as (read, write):
            await shim.server.run(read, write, options)
        tasks.cancel_scope.cancel()


def run(url: str) -> int:
    """Run the shim over stdio against the server at `url` until stdin closes."""
    anyio.run(serve, url)
    return 0
